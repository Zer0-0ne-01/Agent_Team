// Local Edge regression, no reload between tasks. Opt in to one free LLM chain and one role retry.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const live = process.argv.includes("--free-llm");
const site = "http://127.0.0.1:5173/";
const dir = process.env.AUDIT_SCREENSHOTS || "artifacts/stability";
(async () => {
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 980 },
      locale: "ru-RU",
      permissions: ["clipboard-read", "clipboard-write"],
    });
    page.setDefaultTimeout(24000);
    fs.mkdirSync(dir, { recursive: true });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.name));
    await page.goto(site, { waitUntil: "networkidle" });
    await page.click(".welcome-actions .primary");
    const snapshot = () =>
      page.evaluate(() =>
        Array.from(document.querySelectorAll(".station-ring"), (n) => [
          n.getAttribute("cx"),
          n.getAttribute("cy"),
        ]),
      );
    async function shot(name, selector) {
      await page.waitForTimeout(450);
      await page.locator(selector).screenshot({
        path: dir + "/" + name + ".png",
        animations: "disabled",
      });
    }
    for (const id of [
      "lte_stress",
      "lte_latest",
      "peak",
      "netdata",
      "city",
      "station_failure",
      "event",
      "normal",
      "lte_peak",
    ]) {
      const horizon = id === "city" ? 60 : id === "netdata" ? 30 : 15;
      if (!(await page.locator("#task-prompt").isVisible()))
        await page.click(".new-task");
      const prompt =
        "Оцени риск перегрузки и ёмкость сети. Сравни прогноз с базовой моделью. Назови ограничения измерений.";
      await page.fill("#task-prompt", prompt);
      await page.selectOption("#task-scenario", id);
      await page.selectOption("#task-horizon", String(horizon));
      if (id === "lte_stress" && live) await page.check(".llm-option input");
      let sent = page.waitForResponse(
        (r) =>
          r.url().endsWith("/api/tasks") && r.request().method() === "POST",
      );
      await page.click("button[type=submit]");
      let response = await sent;
      assert.equal(response.status(), 202);
      const key = (await response.json()).task_id;
      const url = site + "api/tasks/" + key;
      const get = async (suffix) =>
        (await page.request.get(url + suffix)).json();
      const wait = async () => {
        for (let i = 0; i < 360; i++) {
          let task = await get("");
          assert.equal(task.input.prompt, prompt);
          if (task.status.startsWith("completed")) {
            await page.waitForTimeout(3100);
            return get("/result");
          }
          assert.notEqual(task.status, "failed");
          await page.waitForTimeout(800);
        }
        throw Error("Task timeout");
      };
      let r = await wait();
      await page.waitForSelector(".forecast-svg");
      const measured = ["netdata", "city"].includes(id);
      const check = async () => {
        if (measured)
          assert.equal(
            await page.locator(".network-panel g[role=button]").count(),
            r.forecast.length,
          );
        else {
          assert.equal(
            await page.locator(".station").count(),
            r.network.stations.length,
          );
          assert.equal(
            await page.locator(".network-link").count(),
            r.network.links.length,
          );
          assert.equal(await page.locator(".station.unknown").count(), 0);
        }
      };
      await check();
      console.log(
        id,
        key,
        r.network.stations.length,
        r.network.links.length,
        r.analysis.llm_attempts?.map((a) => [
          a.role,
          a.http,
          a.outcome,
          a.completion_tokens,
        ]),
      );
      let original = await snapshot();
      if (r.simulation) {
        await page.getByRole("button", { name: "После", exact: true }).click();
        await check();
        assert.deepEqual(await snapshot(), original);
        await page
          .getByRole("button", { name: "До оптимизации", exact: true })
          .click();
      }
      if (id === "lte_stress" && live) {
        await page
          .locator(".agent-diagnostics summary")
          .evaluateAll((list) => list.forEach((e) => e.click()));
        await shot("diagnostics", ".agents");
        await page.getByText("Копировать диагностику").first().click();
        const copied = JSON.parse(
          await page.evaluate(() => navigator.clipboard.readText()),
        );
        assert.equal(copied.role, "Data Analyst");
        assert.ok(!JSON.stringify(copied).includes(prompt));
        if (!r.analysis.llm_attempts.some((a) => a.limit === "daily")) {
          const retry = page.waitForResponse((r) =>
            r.url().endsWith("/agents/analyst/retry"),
          );
          await page.getByText("Повторить агента").first().click();
          assert.equal((await retry).status(), 202);
          let after = await wait();
          for (const field of [
            "simulation",
            "forecast",
            "network",
            "metrics",
            "history",
          ])
            assert.deepEqual(after[field], r[field]);
          assert.deepEqual(
            after.analysis.llm_attempts.filter(
              (x) => x.role !== "Data Analyst",
            ),
            r.analysis.llm_attempts.filter((x) => x.role !== "Data Analyst"),
          );
          console.log(
            "retry",
            after.analysis.llm_attempts
              .slice(r.analysis.llm_attempts.length)
              .map((a) => [a.http, a.outcome]),
          );
          await check();
          assert.deepEqual(await snapshot(), original);
        }
        await page.setViewportSize({ width: 390, height: 900 });
        await page.waitForTimeout(500);
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth - innerWidth,
          ),
          0,
        );
        await shot("mobile", ".agent-card.orange");
        await page.setViewportSize({ width: 1440, height: 980 });
      }
      if (["lte_stress", "lte_latest", "city", "netdata", "peak"].includes(id))
        await shot(id, ".network-grid");
    }
    assert.deepEqual(errors, []);
    console.log("PASS");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.name, e.message.slice(0, 300));
  process.exitCode = 1;
});
