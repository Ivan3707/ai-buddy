import { test, expect } from '@playwright/test';
import { login } from './session';
import { performance } from 'node:perf_hooks';
import {
  mkdirSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';

const WARMUP = 3;
const RUNS = 30;
const THRESHOLD_MS = 1000;

function percentile(values: number[], p: number): number {
  const sorted = [...values].sort((a, b) => a - b);

  const index = Math.max(
    0,
    Math.ceil(sorted.length * p / 100) - 1
  );

  return sorted[index];
}
test('Web navigation performance baseline', async ({ page }) => {
  test.setTimeout(600_000);

  await login(page, 'backend.intern');
  const nav = page.getByRole('navigation', { name: 'Основная навигация' });

  const scenarios = [
    { name: 'checklists', button: nav.getByRole('button', { name: 'Задачи' }), ready: page.locator('.kanban-card-top').first() },
    { name: 'calendar', button: nav.getByRole('button', { name: 'Календарь' }), ready: page.locator('.cal-grid') },
    { name: 'profile', button: page.getByRole('button', { name: 'Профиль' }), ready: page.getByRole('dialog', { name: 'Профиль' }) },
  ];

  const rows: string[] = [
    'scenario,run,duration_ms',
  ];

  for (const scenario of scenarios) {
    const samples: number[] = [];

    for (let i = -WARMUP; i < RUNS; i++) {
      // Подготавливаем одинаковое исходное состояние.
      // Both home and calendar fetch events. Observe each new request before
      // clicking so a late reply from the mini calendar cannot mask a failure.
      const calendarRequest = () => scenario.name === 'calendar'
        ? page.waitForRequest(r => r.url().endsWith('/api/calendar/events') && r.method() === 'GET')
        : undefined;
      const homeEvents = calendarRequest();
      await nav.getByRole('button', { name: 'Главная' }).click();
      await expect(page.locator('.home-top')).toBeVisible();
      await homeEvents;

      const events = calendarRequest();
      const start = performance.now();
      await scenario.button.click();
      await expect(scenario.ready).toBeVisible();
      const duration = performance.now() - start;

      // Keep the visual timing comparable, but reject failed loads.
      if (events) {
        const response = await (await events).response();
        if (!response) throw new Error('Calendar request failed');
        expect(response.status()).toBe(200);
        expect(Array.isArray(await response.json())).toBe(true);
      }
      await expect(page.getByRole('alert')).toHaveCount(0);
      if (scenario.name === 'profile') {
        await page.keyboard.press('Escape');
        await expect(scenario.ready).toBeHidden();
      }

      // Отбрасываем прогревочные измерения.
      if (i < 0) {
        continue;
      }

      samples.push(duration);

      rows.push(
        `${scenario.name},${i + 1},${duration.toFixed(2)}`
      );
    }

    const summary = {
      scenario: scenario.name,
      samples: samples.length,
      p50_ms: Math.round(percentile(samples, 50)),
      p95_ms: Math.round(percentile(samples, 95)),
      p99_ms: Math.round(percentile(samples, 99)),
      max_ms: Math.round(Math.max(...samples)),
      over_1000ms: samples.filter(
        value => value >= THRESHOLD_MS
      ).length,
    };

    console.log(JSON.stringify(summary));
  }

  const output = path.resolve(
    'load-results/web-performance.csv'
  );

  mkdirSync(path.dirname(output), { recursive: true });

  writeFileSync(
    output,
    rows.join('\n') + '\n',
    'utf8'
  );

  console.log(`Saved measurements: ${output}`);
});
