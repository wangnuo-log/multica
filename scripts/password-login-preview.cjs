const { chromium } = require('@playwright/test');
(async () => {
  const origin = new URL(process.env.MULTICA_PREVIEW_URL || 'http://localhost:3000').origin;
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
  try {
    const context = await browser.newContext({ ignoreHTTPSErrors: process.env.MULTICA_PREVIEW_ALLOW_SELF_SIGNED === '1', locale: 'en-US', viewport: { width: 1280, height: 900 } });
    await context.addCookies([{ name: 'multica-locale', value: 'en', url: origin, secure: origin.startsWith('https:'), sameSite: 'Lax' }]);
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', () => errors.push('pageerror'));
    await page.goto(origin + '/login', { waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.locator('#login-password').waitFor({ timeout: 60000 });
    if (await page.locator('#login-password').getAttribute('type') !== 'password') throw Error('password field is not masked');
    if (!await page.locator('#login-email').isVisible()) throw Error('email field missing');
    if (await page.locator('input[autocomplete="one-time-code"]').count()) throw Error('legacy code input visible');
    if (errors.length) throw Error('browser page errors');
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(1000);
    if (!await page.locator('label[for=\"login-password\"]').innerText()) throw Error('password label missing');
    await page.screenshot({ path: process.env.MULTICA_PREVIEW_SCREENSHOT || 'password-login.png', fullPage: true });
    console.log(JSON.stringify({ anonymous_login_ui: true, email_field: true, masked_password_field: true, page_errors: 0 }));
  } finally { await browser.close(); }
})().catch(() => { console.error('Anonymous login UI verification failed'); process.exitCode = 1; });
