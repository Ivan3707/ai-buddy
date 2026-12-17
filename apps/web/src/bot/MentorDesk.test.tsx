import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MentorDesk } from './MentorDesk';

const q = { id: 'q1', intern_name: 'Спайк', question: 'Как получить доступ?', context: '', status: 'open', answer: null, created_at: '2026-11-14T10:00:00Z' };
vi.mock('./api', () => ({ bot: { metrics: vi.fn(), questions: vi.fn(), draft: vi.fn(), answer: vi.fn() } }));
import { bot } from './api';
const api = vi.mocked(bot);

beforeEach(() => {
  vi.resetAllMocks();
  api.metrics.mockResolvedValue(null as never);
  api.questions.mockResolvedValue([q] as never);
  api.answer.mockResolvedValue(undefined as never);
});

describe('вопросы стажёров', () => {
  it('показывает события без оценки решения вопроса или экономии', async () => {
    api.metrics.mockResolvedValue({
      questions_total: 9, answered_by_bot: 5, chat_errors: 1,
      direct_questions: 2, escalated_to_mentor: 3, actions_executed: 6,
    });
    render(<MentorDesk token="t" />);
    expect((await screen.findByText('ответов бота')).parentElement).toHaveTextContent('5');
    expect(screen.getByText('ошибок чата').parentElement).toHaveTextContent('1');
    expect(screen.getByText('прямых вопросов наставнику').parentElement).toHaveTextContent('2');
    expect(screen.getByText('подтверждённых передач из чата').parentElement).toHaveTextContent('3');
    expect(screen.queryByText(/закрыл сам|без наставника|сэкономлено|%|мин$/)).toBeNull();
  });

  it('наставник отвечает сам кнопкой «Ответить»', async () => {
    render(<MentorDesk token="t" />);
    expect(await screen.findByRole('button', { name: /AI-черновик ответа/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Ответить' }));
    await userEvent.type(screen.getByLabelText('Ваш ответ'), 'Напиши в чат команды');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить стажёру' }));
    await waitFor(() => expect(api.answer).toHaveBeenCalledWith('t', 'q1', 'Напиши в чат команды'));
  });
});
