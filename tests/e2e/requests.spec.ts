import { expect, test, type Page } from '@playwright/test';
import { login } from './session';

// Playwright locators need an open shadow root. Limit the override to the
// test intern's widget. All requests still go through the application.
async function openWidget(page: Page) {
  await page.addInitScript(() => {
    const attach = Element.prototype.attachShadow;
    Element.prototype.attachShadow = function (options) {
      return attach.call(this, this.localName === 'ai-buddy-character'
        ? { ...options, mode: 'open' } : options);
    };
  });
  await login(page, 'frontend.intern');
  await page.getByRole('button', { name: /Бади: открыть чат/ }).click();
  await page.getByRole('button', { name: 'Развернуть', exact: true }).click();
  return page.locator('ai-buddy-character');
}

test('Вопрос стажёра попадает к наставнику, ответ возвращается в историю', async ({ page, browser }) => {
  const widget = await openWidget(page);
  const question = `Как получить доступ к проекту ${Date.now()}?`;
  const answer = 'Оставьте заявку через форму доступа.';
  const questions = widget.getByRole('tab', { name: 'Вопросы наставнику' });
  await questions.click();
  await widget.locator('textarea[name=question]').fill(question);
  await widget.getByRole('button', { name: 'Отправить наставнику' }).click();
  const row = widget.locator('.q-list .req').filter({ hasText: question });
  await expect(row).toContainText('ждёт ответа');

  const buddy = await browser.newPage();
  try {
    await login(buddy, 'buddy');
    await buddy.getByRole('navigation').getByRole('button', { name: 'Вопросы' }).click();
    const item = buddy.getByRole('article').filter({ hasText: question });
    await item.getByRole('button', { name: 'Ответить', exact: true }).click();
    await item.getByLabel('Ваш ответ').fill(answer);
    await item.getByRole('button', { name: 'Отправить стажёру' }).click();
    await expect(item).toHaveCount(0);
  } finally {
    await buddy.close();
  }
  await widget.getByRole('tab', { name: 'Чат' }).click();
  await questions.click();
  await expect(row).toContainText(answer);
  await expect(row).toContainText('отвечен');
});

test('Отпуск из чата проходит согласование и переживает частичный отказ списка', async ({ page, browser }) => {
  const widget = await openWidget(page);
  const input = widget.locator('.composer textarea');
  await input.fill('Хочу оформить отпуск');
  await input.press('Enter');
  const form = widget.locator('.chat-form');
  await expect(form.locator('[name=kind]')).toHaveValue('vacation');
  const year = new Date().getFullYear() + 1;
  await form.locator('[name=date_from]').fill(`${year}-02-10`);
  await form.locator('[name=date_to]').fill(`${year}-02-15`);
  const created = page.waitForResponse(r => r.url().endsWith('/api/requests') && r.request().method() === 'POST');
  await form.getByRole('button', { name: 'Отправить' }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  const { number } = await response.json();
  expect(number).toMatch(/^ABS-\d+$/);

  const requests = widget.getByRole('tab', { name: 'Заявки' });
  const chat = widget.getByRole('tab', { name: 'Чат' });
  const row = widget.locator('.r-list .req').filter({ hasText: number });
  await requests.click();
  await expect(row).toContainText(/на согласовании/i);
  await chat.click();
  await page.route('**/api/requests', route => route.fulfill({ status: 503, json: { error: 'unavailable' } }));
  await requests.click();
  await expect(widget.getByText(/История неполная/)).toBeVisible();
  await expect(row).toContainText('Последний известный статус');

  const lead = await browser.newPage();
  try {
    await login(lead, 'teamlead');
    await lead.getByRole('navigation').getByRole('button', { name: 'Заявки' }).click();
    const request = lead.locator('.desk-request').filter({ hasText: number });
    await expect(request).toContainText(`отпуск: ${year}-02-10 — ${year}-02-15`);
    const popup = lead.waitForEvent('popup');
    await request.getByRole('link', { name: 'Согласовать' }).click();
    const portal = await popup;
    await portal.getByRole('button', { name: 'Согласовать' }).click();
    await expect(portal.locator('.portal-status')).toHaveText('Согласована');
  } finally {
    await lead.close();
  }
  await page.unroute('**/api/requests');
  await chat.click();
  await requests.click();
  await expect(row).toContainText(/согласована/i);
  await expect(widget.getByText(/История неполная/)).toHaveCount(0);
});
