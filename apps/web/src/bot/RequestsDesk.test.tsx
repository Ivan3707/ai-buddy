import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RequestsDesk } from './RequestsDesk';

const req = (id: string, status: string) => ({
  request: { id, number: `ABS-${id}`, type: 'leave_request', status, params: { kind: 'day_off', date_from: '2026-12-01', date_to: '2026-12-01' } },
  intern_id: 'i', intern_name: 'Стажёр',
});
afterEach(() => vi.unstubAllGlobals());

function mockRequests() {
  const pending = [req('1', 'pending_approval')];
  const decisions = Array.from({ length: 101 }, (_, i) => req(String(i + 2), i % 2 ? 'rejected' : 'approved'));
  vi.stubGlobal('fetch', async (path: string) => {
    const params = new URL(path, location.origin).searchParams;
    const offset = Number(params.get('offset'));
    const limit = Number(params.get('limit') ?? 100);
    switch (params.get('status')) {
      case 'pending_approval': return Response.json(pending);
      case 'history': return Response.json(decisions.slice(offset, offset + limit));
      default: return Response.json([...pending, ...decisions.slice(0, 100)]);
    }
  });
}

describe('RequestsDesk', () => {
  it('оставляет старую заявку в очереди и счётчике при 101 решении', async () => {
    mockRequests();
    render(<RequestsDesk token="t" />);
    expect(await screen.findByText('Согласовать')).toHaveAttribute('href', '/portal/requests/assistant/1');
    expect(screen.getByRole('heading', { name: 'Заявки стажёров 1' })).toBeVisible();
    expect(screen.queryByText('ABS-2')).not.toBeInTheDocument();
  });

  it('показывает решения за пределами первой сотни и возвращается к предыдущей странице', async () => {
    mockRequests();
    render(<RequestsDesk token="t" />);
    await userEvent.click(screen.getByRole('button', { name: 'История решений' }));
    expect(await screen.findByText('ABS-2')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Далее' }));
    expect(await screen.findByText('ABS-52')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Далее' }));
    expect(await screen.findByText('ABS-102')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Далее' })).toBeDisabled();
    expect(screen.getByText('ABS-1')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Назад' }));
    expect(await screen.findByText('ABS-52')).toBeVisible();
    expect(screen.queryByText('ABS-102')).not.toBeInTheDocument();
  });

  it('кнопка и статусы используют один класс формы', async () => {
    mockRequests();
    render(<RequestsDesk token="t" />);
    expect(await screen.findByText('Согласовать')).toHaveClass('req-action', 'is-action');
    await userEvent.click(screen.getByRole('button', { name: 'История решений' }));
    expect((await screen.findAllByText('согласована'))[0]).toHaveClass('req-action', 'is-approved');
    expect(screen.getAllByText('отклонена')[0]).toHaveClass('req-action', 'is-rejected');
  });
});
