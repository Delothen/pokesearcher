import { defineConfig, devices } from '@playwright/test';

// End-to-end tests run against the REAL stack: Django serving the built React
// bundle (run `npm run build` first). DEBUG=True lets runserver serve the
// bundle from the app's static dir without collectstatic.
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://127.0.0.1:8000',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command:
      'python manage.py migrate --noinput && python manage.py runserver 127.0.0.1:8000 --noreload',
    cwd: '../backend',
    url: 'http://127.0.0.1:8000/api/pokemon-list/',
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { DEBUG: 'True' },
  },
});
