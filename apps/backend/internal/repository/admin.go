package repository

import (
	"context"
	"database/sql"

	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
)

// Staff belong to a lead through current intern assignments, never by free-form team name.
const teamScope = `WITH team AS (
 SELECT id FROM users WHERE active AND (id=$1 OR teamlead_id=$1)
 UNION SELECT b.id FROM users i JOIN users b ON b.id=i.buddy_id
 WHERE i.active AND i.role='intern' AND i.teamlead_id=$1 AND b.active AND b.role='buddy'
) `

type AdminRepository struct {
	db   DBTX
	lead uuid.UUID
}

func NewAdminRepository(db DBTX, lead uuid.UUID) *AdminRepository {
	return &AdminRepository{db: db, lead: lead}
}
func (r *AdminRepository) AnswerFeedback(ctx context.Context) (model.AnswerFeedback, error) {
	out := model.AnswerFeedback{Items: []model.AnswerFeedbackItem{}}
	err := r.db.QueryRowContext(ctx, teamScope+`
 SELECT count(*) FILTER(WHERE feedback='up'),count(*) FILTER(WHERE feedback='down')
 FROM chat_messages m JOIN chat_conversations c ON c.id=m.conversation_id WHERE c.user_id IN (SELECT id FROM team)`, r.lead).Scan(&out.Up, &out.Down)
	return out, err
}

func (r *AdminRepository) RestartOnboarding(ctx context.Context, userID string) error {
	res, e := r.db.ExecContext(ctx, `UPDATE users SET last_login_at=NULL WHERE id=$1::uuid AND role='intern' AND active AND teamlead_id=$2`, userID, r.lead)
	if e != nil {
		return e
	}
	n, _ := res.RowsAffected()
	if n == 0 {
		return sql.ErrNoRows
	}
	return nil
}
func (r *AdminRepository) Accounts(ctx context.Context) ([]model.AdminAccount, error) {
	rows, e := r.db.QueryContext(ctx, teamScope+`SELECT u.id::text,u.email,COALESCE(u.first_name,''),COALESCE(u.last_name,''),u.role,COALESCE(u.profession,''),COALESCE(u.team,''),COALESCE(u.department,''),COALESCE(NULLIF(trim(COALESCE(b.first_name,'')||' '||COALESCE(b.last_name,'')),''),b.email,''),COALESCE(NULLIF(trim(COALESCE(t.first_name,'')||' '||COALESCE(t.last_name,'')),''),t.email,''),u.created_at,u.last_login_at,(SELECT count(*)FROM auth_sessions a WHERE a.user_id=u.id AND a.revoked_at IS NULL AND a.expires_at>now())FROM users u LEFT JOIN users b ON b.id=u.buddy_id AND b.id IN (SELECT id FROM team) LEFT JOIN users t ON t.id=u.teamlead_id AND t.id IN (SELECT id FROM team) WHERE u.id IN (SELECT id FROM team) ORDER BY CASE u.role WHEN 'teamlead'THEN 0 WHEN 'buddy'THEN 1 ELSE 2 END,u.created_at,u.email`, r.lead)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []model.AdminAccount{}
	for rows.Next() {
		var v model.AdminAccount
		if e := rows.Scan(&v.ID, &v.Email, &v.FirstName, &v.LastName, &v.Role, &v.Profession, &v.Team, &v.Department, &v.BuddyName, &v.TeamleadName, &v.CreatedAt, &v.LastLoginAt, &v.ActiveSessions); e != nil {
			return nil, e
		}
		out = append(out, v)
	}
	return out, rows.Err()
}
func (r *AdminRepository) HintCounts(ctx context.Context) (map[string]int, error) {
	var pending, processing, ready, unread int
	err := r.db.QueryRowContext(ctx, teamScope+`
 SELECT count(*) FILTER(WHERE h.status='pending'),count(*) FILTER(WHERE h.status='processing'),
 count(*) FILTER(WHERE h.status='ready'),count(*) FILTER(WHERE h.status='ready' AND h.read_at IS NULL)
 FROM task_hints h JOIN user_checklist_progress p ON p.id=h.progress_id WHERE p.user_id IN (SELECT id FROM team)`, r.lead).Scan(&pending, &processing, &ready, &unread)
	return map[string]int{"pending": pending, "processing": processing, "ready": ready, "unread": unread}, err
}
func (r *AdminRepository) Ping(ctx context.Context) error {
	var one int
	return r.db.QueryRowContext(ctx, `SELECT 1`).Scan(&one)
}
func (r *AdminRepository) Counters(ctx context.Context) (model.AdminCounters, error) {
	out := model.AdminCounters{UsersByRole: map[string]int{"intern": 0, "buddy": 0, "teamlead": 0}}
	rows, e := r.db.QueryContext(ctx, teamScope+`SELECT role,count(*)FROM users WHERE id IN (SELECT id FROM team) GROUP BY role`, r.lead)
	if e != nil {
		return out, e
	}
	for rows.Next() {
		var role string
		var n int
		if e := rows.Scan(&role, &n); e != nil {
			rows.Close()
			return out, e
		}
		out.UsersByRole[role] = n
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return out, e
	}
	e = r.db.QueryRowContext(ctx, teamScope+`SELECT
 (SELECT count(*)FROM mentor_questions WHERE intern_id IN (SELECT id FROM team) AND status='open'),
 (SELECT count(*)FROM service_requests WHERE user_id IN (SELECT id FROM team) AND status='pending_approval'),
 (SELECT count(*)FROM chat_messages m JOIN chat_conversations c ON c.id=m.conversation_id WHERE c.user_id IN (SELECT id FROM team) AND m.created_at>=date_trunc('day',now())),
 (SELECT count(*)FROM auth_sessions WHERE user_id IN (SELECT id FROM team) AND revoked_at IS NULL AND expires_at>now())`, r.lead).Scan(&out.OpenQuestions, &out.PendingRequests, &out.MessagesToday, &out.ActiveSessions)
	return out, e
}

type NotificationCounts struct{ OpenQuestions, AnsweredQuestions, PendingRequests, OpenAccess, Overdue int }

const overdueFilter = `p.status='active' AND p.hidden_at IS NULL AND p.activated_at IS NOT NULL AND COALESCE(p.estimated_minutes_override,i.estimated_minutes)IS NOT NULL AND p.activated_at+COALESCE(p.estimated_minutes_override,i.estimated_minutes)*interval '1 minute'<now()`

func (r *AdminRepository) NotificationCounts(ctx context.Context) (NotificationCounts, error) {
	var v NotificationCounts
	e := r.db.QueryRowContext(ctx, teamScope+`SELECT
 (SELECT count(*)FROM mentor_questions WHERE intern_id IN (SELECT id FROM team) AND status='open'),
 (SELECT count(*)FROM mentor_questions WHERE intern_id IN (SELECT id FROM team) AND status='answered'),
 (SELECT count(*)FROM service_requests WHERE user_id IN (SELECT id FROM team) AND status='pending_approval'),
 (SELECT count(*)FROM corporate_access_requests WHERE user_id IN (SELECT id FROM team) AND status='open'),
 (SELECT count(*)FROM user_checklist_progress p JOIN checklist_items i ON i.id=p.checklist_item_id WHERE p.user_id IN (SELECT id FROM team) AND `+overdueFilter+`)`, r.lead).Scan(&v.OpenQuestions, &v.AnsweredQuestions, &v.PendingRequests, &v.OpenAccess, &v.Overdue)
	return v, e
}
func (r *AdminRepository) StuckTasks(ctx context.Context) ([]model.StuckTask, error) {
	rows, e := r.db.QueryContext(ctx, `SELECT COALESCE(p.title_override,i.title),u.email,COALESCE(h.status,'none'),COALESCE(h.text,'')FROM user_checklist_progress p JOIN checklist_items i ON i.id=p.checklist_item_id JOIN users u ON u.id=p.user_id LEFT JOIN task_hints h ON h.progress_id=p.id WHERE u.active AND u.teamlead_id=$1 AND `+overdueFilter+` ORDER BY p.activated_at LIMIT 10`, r.lead)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []model.StuckTask{}
	for rows.Next() {
		var v model.StuckTask
		if e := rows.Scan(&v.Task, &v.UserEmail, &v.Hint, &v.HintText); e != nil {
			return nil, e
		}
		out = append(out, v)
	}
	return out, rows.Err()
}
