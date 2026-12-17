import { useEffect, useState } from 'react';
import { bot, REQUEST_STATUS, type ServiceRequest } from './api';

// Teamlead side: the interns' requests. "Согласовать" opens the request in the corporate portal (mock), where the decision
// and the comment are made. Buddies do not approve requests.

const WORDS: Record<string, string> = { day_off: 'отгул', vacation: 'отпуск', read: 'чтение', write: 'запись', admin: 'админ' };
const describe = (r: ServiceRequest) => r.type === 'leave_request'
  ? `${WORDS[r.params.kind] ?? r.params.kind}: ${r.params.date_from}${r.params.date_to !== r.params.date_from ? ` — ${r.params.date_to}` : ''}`
  : `${r.params.system} · ${r.params.resource} · ${WORDS[r.params.access_level] ?? r.params.access_level}`;

export function RequestsDesk({ token }: { token: string }) {
  const [expanded, setExpanded] = useState(false);
  return <div className="desk">
    <RequestList token={token} />
    <section className="staff-card">
      <button className="btn-ghost" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>История решений</button>
      {expanded && <RequestList token={token} history />}
    </section>
  </div>;
}

const PAGE_SIZE = 50;

function RequestList({ token, history = false }: { token: string; history?: boolean }) {
  const [page, setPage] = useState(0);
  const [items, setItems] = useState<{ request: ServiceRequest; intern_name: string }[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    setItems(null);
    setError('');
    let cancelled = false;
    async function load() {
      try {
        const rows = await bot.staffRequests(token, history ? { limit: PAGE_SIZE + 1, offset: page * PAGE_SIZE } : undefined);
        if (!cancelled) { setItems(rows); setError(''); }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Ошибка');
      }
    }
    void load();
    const id = setInterval(load, 15000);
    return () => { cancelled = true; clearInterval(id); };
  }, [token, history, page]);

  const shown = history ? items?.slice(0, PAGE_SIZE) : items;

  return <div className={history ? undefined : 'staff-card'}>
    {!history && <>
      <span className="eyebrow">Корпоративные сервисы (демо)</span>
      <h2>Заявки стажёров {items && items.length > 0 && <span className="count-badge">{items.length}</span>}</h2>
    </>}
    {error && <p className="notice error">{error}</p>}
    {!items && !error && <p className="muted">Загружаем…</p>}
    {items?.length === 0 && <p className="muted">{history ? 'Решений пока нет.' : 'Нет заявок на согласование.'}</p>}
    {history && (page > 0 || (items && items.length > PAGE_SIZE)) && <div className="desk-tabs">
      <button className="btn-ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>Назад</button>
      <span>Страница {page + 1}</span>
      <button className="btn-ghost" disabled={!items || items.length <= PAGE_SIZE} onClick={() => setPage(page + 1)}>Далее</button>
    </div>}
    {shown?.map(({ request: r, intern_name }) => <div className="desk-request" key={r.id}>
        <div><b>{r.number}</b> · {intern_name || 'Стажёр'}<br /><small className="muted">{describe(r)}{r.params.justification ? ` · ${r.params.justification}` : ''}</small>
          {r.decision_comment && <><br /><small className="muted">Комментарий: {r.decision_comment}</small></>}</div>
        {r.status === 'pending_approval'
          ? <a className="req-action is-action" href={`/portal/requests/assistant/${r.id}`} target="_blank" rel="noreferrer">Согласовать</a>
          : <a className={`req-action is-${r.status}`} href={`/portal/requests/assistant/${r.id}`} target="_blank" rel="noreferrer">{REQUEST_STATUS[r.status]}</a>}
      </div>)}
  </div>;
}
