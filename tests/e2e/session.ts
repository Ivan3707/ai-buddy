import { expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';

export async function login(page: Page, role: string) {
  const file = process.env.E2E_CREDENTIALS_FILE;
  if (!file) throw new Error('E2E_CREDENTIALS_FILE is required');
  const accounts: { email: string; password: string }[] = JSON.parse(readFileSync(file, 'utf8'));
  const account = accounts.find(item => item.email === `${role}@demo.example`);
  if (!account) throw new Error(`Missing synthetic account: ${role}`);

  await page.goto('/');
  await page.locator('.auth-form input[type=text]').fill(account.email);
  await page.locator('.auth-form input[type=password]').fill(account.password);
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page.getByRole('navigation', { name: 'Основная навигация' })).toBeVisible();
  const skip = page.getByRole('button', { name: 'Пропустить', exact: true });
  if (await skip.isVisible()) await skip.click();
}
