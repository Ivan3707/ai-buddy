// This file runs in its own Node process.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { flush } from './dom.js';
import { mountWidget, submit } from './widget-harness.js';

process.env.TZ = 'Europe/Moscow';

for (const source of ['chat', 'requests']) {
  test(`${source} uses local tomorrow when opening leave after midnight`, async t => {
    t.mock.timers.enable({apis: ['Date', 'setTimeout', 'setInterval'], now: Date.parse('2026-12-31T23:59:00+03:00')});
    const w = await mountWidget({handlers: {'requests-list': {requests: []}}});
    t.after(() => w.api.remove());
    await w.open();
    w.$('.mode').click();
    await flush();
    t.mock.timers.setTime(Date.parse('2027-01-01T00:30:00+03:00'));
    let form;
    if (source === 'chat') {
      await w.send('Хочу оформить отпуск');
      w.lastStream().view({finished: true, mood: 'idle', form: {type: 'leave_request', prefill: {kind: 'vacation'}}});
      form = w.$('.form-card form');
    } else {
      w.$('.tabs [data-tab=reqs]').click();
      await flush();
      w.$('.r-new').click();
      form = w.$('.r-form');
    }
    assert.equal(form.date_from.value, '2027-01-02');
    if (source === 'requests') {
      assert.equal(form.date_to.value, '2027-01-02');
      assert.equal(form.date_from.min, '2027-01-02');
      assert.equal(form.date_to.min, '2027-01-02');
    }
  });
}

test('mock leave form sends only the selected range on explicit submission', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval']});
  const w = await mountWidget({handlers: {'request-create': {request: {number: 'ABS-1'}}}});
  t.after(() => w.api.remove());
  await w.open();
  await w.send('Оформи отпуск с 10 по 15 февраля 2027');
  w.lastStream().view({finished: true, mood: 'idle', form: {type: 'leave_request', prefill: {kind: 'vacation'}}});
  const form = w.$('.form-card form');
  form.date_from.value = '2027-02-10';
  form.date_to.value = '2027-02-15';
  const requests = () => w.calls.filter(c => c.op === 'request-create');
  assert.equal(requests().length, 0);
  submit(form);
  await flush();
  assert.equal(requests().length, 1);
  assert.equal(requests()[0].type, 'leave_request');
  assert.deepEqual(requests()[0].params, {kind: 'vacation', date_from: '2027-02-10', date_to: '2027-02-15', comment: ''});
});
