package main

import (
	"context"
	"database/sql"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"

	_ "github.com/jackc/pgx/v5/stdlib"

	"github.com/nvkmaksim/ai-buddy/backend/migrations"
)

func TestCatalogScriptBodyRejectsMissingMarkers(t *testing.T) {
	for _, body := range []string{"SELECT 1", "\nBEGIN;\nSELECT 1", "\nCOMMIT;"} {
		if _, err := scriptBody(body); err == nil {
			t.Fatalf("accepted incomplete transaction markers: %q", body)
		}
	}
	for _, name := range catalogScripts {
		data, err := os.ReadFile(filepath.Join("..", "..", "scripts", name))
		if err != nil {
			t.Fatal(err)
		}
		body, err := scriptBody(string(data))
		if err != nil || !strings.Contains(body, "INSERT") {
			t.Fatalf("%s: missing executable catalog body: %v", name, err)
		}
	}
}

func TestInitCatalogCLIIdempotentOnIsolatedDatabase(t *testing.T) {
	dsn := os.Getenv("TEST_CATALOG_DATABASE_URL")
	if dsn == "" {
		t.Skip("TEST_CATALOG_DATABASE_URL is not set")
	}
	u, err := url.Parse(dsn)
	if err != nil {
		t.Fatal(err)
	}
	name := strings.TrimPrefix(u.Path, "/")
	if !strings.HasPrefix(name, "ai_buddy_verify_") {
		t.Fatalf("unsafe DB %q", name)
	}
	db, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	ctx := context.Background()
	var version int
	if err := db.QueryRowContext(ctx, `SELECT COALESCE(MAX(version_id),0) FROM goose_db_version WHERE is_applied`).Scan(&version); err != nil || int64(version) != migrations.LatestVersion() {
		t.Fatalf("schema version=%d err=%v", version, err)
	}
	t.Setenv("DB_HOST", u.Hostname())
	t.Setenv("DB_PORT", u.Port())
	t.Setenv("DB_USER", u.User.Username())
	t.Setenv("DB_NAME", name)
	password, _ := u.User.Password()
	t.Setenv("DB_PASSWORD", password)
	t.Setenv("DB_SSLMODE", "disable")
	oldDir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Chdir(filepath.Join("..", "..")); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chdir(oldDir) })
	for attempt := 1; attempt <= 2; attempt++ {
		if err := run(); err != nil {
			t.Fatalf("catalog run %d: %v", attempt, err)
		}
		var checklists, stages, items int
		if err := db.QueryRowContext(ctx, `SELECT count(*) FROM checklists`).Scan(&checklists); err != nil {
			t.Fatal(err)
		}
		if err := db.QueryRowContext(ctx, `SELECT count(*) FROM checklist_stages`).Scan(&stages); err != nil {
			t.Fatal(err)
		}
		if err := db.QueryRowContext(ctx, `SELECT count(*) FROM checklist_items`).Scan(&items); err != nil {
			t.Fatal(err)
		}
		if checklists != 4 || stages != 12 || items != 36 {
			t.Fatalf("run %d catalog counts: checklists=%d stages=%d items=%d", attempt, checklists, stages, items)
		}
	}
	// Real assignments append private rows to the same lists as the shared catalog.
	var intern string
	if err := db.QueryRowContext(ctx, `INSERT INTO users(email,password_hash,role,profession)
 VALUES ('catalog-test@demo.example','unused','intern','ml') RETURNING id`).Scan(&intern); err != nil {
		t.Fatal(err)
	}
	defer db.ExecContext(ctx, `DELETE FROM users WHERE id=$1`, intern)
	defer db.ExecContext(ctx, `DELETE FROM checklist_items WHERE assigned_user_id=$1`, intern)
	if _, err := db.ExecContext(ctx, `INSERT INTO checklist_items(checklist_id,stage_id,title,position,assigned_user_id)
 SELECT s.checklist_id,s.id,'Personal assignment',99,$1 FROM checklist_stages s WHERE s.position=1`, intern); err != nil {
		t.Fatal(err)
	}
	if err := run(); err != nil {
		t.Fatalf("catalog with personal assignments: %v", err)
	}
	var retained int
	if err := db.QueryRowContext(ctx, `SELECT count(*) FROM checklist_items WHERE assigned_user_id=$1 AND title='Personal assignment'`, intern).Scan(&retained); err != nil || retained != 4 {
		t.Fatalf("retained assignments=%d err=%v", retained, err)
	}
	// The same extra row in the shared template must still fail validation.
	var extra string
	if err := db.QueryRowContext(ctx, `INSERT INTO checklist_items(checklist_id,stage_id,title,position)
 SELECT checklist_id,id,'Unexpected template item',100 FROM checklist_stages LIMIT 1 RETURNING id`).Scan(&extra); err != nil {
		t.Fatal(err)
	}
	defer db.ExecContext(ctx, `DELETE FROM checklist_items WHERE id=$1`, extra)
	if err := run(); err == nil || !strings.Contains(err.Error(), "items differ") {
		t.Fatalf("expected catalog drift rejection, got %v", err)
	}
}
