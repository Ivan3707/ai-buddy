import { expect, test } from '@playwright/test';
import { login } from './session';

test('Стажёр дорабатывает задание руководителя, наставник принимает вторую попытку', async ({ page: intern, browser }) => {
  const title = `Проверка датасета ${Date.now()}`;
  const feedback = 'Укажите число пропусков в выборке';
  const lead = await browser.newPage();
  const buddy = await browser.newPage();

  async function assignTask() {
    await login(lead, 'teamlead');
    await lead.getByRole('button', { name: 'Команда', exact: true }).click();
    const trainee = lead.getByRole('button', { name: /Кузнецов/ });
    await expect(lead.getByRole('button', { name: '+ Задача' })).toBeVisible();
    if (await trainee.getAttribute('aria-pressed') !== 'true') await trainee.click();
    await lead.getByRole('button', { name: '+ Задача' }).click();
    const form = lead.getByRole('dialog', { name: 'Персональная задача' });
    await form.getByLabel('Название').fill(title);
    await form.getByLabel('Ожидаемый результат').fill('Отчёт о качестве данных');
    await form.getByLabel('Требуется проверка наставника').check();
    await form.getByRole('button', { name: 'Создать задачу' }).click();
    await expect(lead.getByText(title, { exact: true })).toBeVisible();
  }

  const task = intern.getByRole('dialog', { name: `Задача: ${title}` });
  const card = (column: string) => intern.getByRole('region', { name: column, exact: true })
    .getByRole('button', { name: `Открыть задачу «${title}»` });

  async function openTask(column: string) {
    await intern.getByRole('navigation', { name: 'Основная навигация' }).getByRole('button', { name: 'Задачи' }).click();
    await intern.getByRole('button', { name: /Профессиональный/ }).click();
    await card(column).click();
  }

  async function submit(result: string) {
    await task.getByLabel('Комментарий к результату').fill(result);
    await task.getByRole('button', { name: /На проверку/ }).click();
    await expect(task).toBeHidden();
    await expect(card('На проверке')).toBeVisible();
  }

  const review = buddy.getByRole('dialog', { name: `Проверка: ${title}` });

  async function openReview(attempt: number, result: string) {
    await buddy.getByRole('button', { name: 'Команда', exact: true }).click();
    await buddy.getByRole('tab', { name: /На проверку/ }).click();
    await buddy.getByRole('region', { name: 'На проверку' }).getByRole('button', { name: title }).click();
    const submission = review.getByRole('region', { name: 'Текущая отправка' });
    await expect(submission).toContainText(`Попытка ${attempt}`);
    await expect(submission).toContainText(result);
  }

  try {
    await assignTask();
    await login(intern, 'ml.intern');
    await openTask('Активно');
    const draft = 'Данные проверены';
    await submit(draft);

    await login(buddy, 'buddy');
    await openReview(1, draft);
    await review.getByLabel('Комментарий при возврате').fill(feedback);
    await review.getByRole('button', { name: 'Вернуть' }).click();
    await expect(review).toBeHidden();

    await intern.reload();
    await openTask('Активно');
    await expect(task.getByText(feedback, { exact: true })).toBeVisible();
    const revision = 'В выборке 3 пропуска';
    await submit(revision);

    await buddy.reload();
    await openReview(2, revision);
    await review.getByRole('button', { name: 'Принять' }).click();
    await expect(review).toBeHidden();

    await intern.reload();
    await openTask('Завершено');
    await task.getByRole('button', { name: 'История отправок' }).click();
    await expect(task.getByText('Отклонено', { exact: true })).toBeVisible();
    await expect(task.getByText('Одобрено', { exact: true })).toBeVisible();
  } finally {
    await buddy.close();
    await lead.close();
  }
});
