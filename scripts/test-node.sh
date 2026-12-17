#!/bin/sh
# Web (React + Vitest), Chrome extension and API client (node:test), each with an 80% line gate.
# Run through Docker: docker compose -f compose.test.yaml run --rm node
set -eu
out="$PWD/coverage"
mkdir -p "$out"
npm ci --no-audit --no-fund --loglevel=error
echo "== Web"
npm run test:coverage --workspace @ai-buddy/web -- --coverage.reportsDirectory="$out"/web \
  --coverage.thresholds.lines=80
echo "== Chrome extension"
npm run coverage --workspace @ai-buddy/extension
rm -rf "$out"/extension && cp -r apps/extension/coverage "$out"/extension
echo "== API client"
cd packages/client
node --test --experimental-test-coverage --test-coverage-include='index.js' --test-coverage-lines=80 \
  --test-reporter=spec --test-reporter-destination=stdout \
  --test-reporter=lcov --test-reporter-destination="$out"/client.lcov.info test/*.test.js
