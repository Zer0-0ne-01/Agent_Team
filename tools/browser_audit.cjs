// Optional Playwright audit against a local start_site.py instance.
const { chromium } = require("playwright-core");
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const site = "http://127.0.0.1:5173/";
const out = "docs/system/";
const live = process.argv.includes("--free-llm");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
(async () => {
  const b = await chromium.launch({ channel: "msedge", headless: true });
  try {
    const p = await b.newPage({
      viewport: { width: 1440, height: 980 },
      locale: "ru-RU",
    });
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => console.log("pageerror", e.name));
    fs.mkdirSync(out, { recursive: true });
    async function shot(name) {
      await p.evaluate(() => {
        document.activeElement?.blur();
        window.scrollTo(0, 0);
        return document.fonts.ready;
      });
      await pause(500);
      await p.screenshot({
        path: out + name + ".png",
        fullPage: true,
        animations: "disabled",
      });
    }
    await p.goto(site, { waitUntil: "networkidle" });
    await shot("home");
    await p.click(".welcome-actions .primary");
    for (const [id, h] of [
      ["lte_stress", 15],
      ["netdata", 30],
      ["city", 60],
      ["lte_latest", 30],
      ["lte_latest", 60],
      ["netdata", 60],
    ]) {
      if (!(await p.locator("#task-prompt").isVisible()))
        await p.click(".new-task");
      await p.fill(
        "#task-prompt",
        "Проверьте риск перегрузки, динамику и прогноз. Укажите ограничения данных и проверьте допустимость переносов только в модели.",
      );
      await p.selectOption("#task-scenario", id);
      await p.selectOption("#task-horizon", String(h));
      if (live && id === "lte_stress") await p.check(".llm-option input");
      if (id === "lte_stress") await shot("create");
      const posted = p.waitForResponse(
        (r) =>
          r.url().endsWith("/api/tasks") && r.request().method() === "POST",
      );
      await p.click("button[type=submit]");
      let response = await posted;
      assert.equal(response.status(), 202);
      let key = (await response.json()).task_id;
      let url = site + "api/tasks/" + key,
        states = new Set(),
        animations = new Set(),
        t = Date.now(),
        task;
      while (Date.now() - t < 180000) {
        task = await (await p.request.get(url)).json();
        states.add(task.status);
        for (const name of await p.evaluate(() =>
          document.getAnimations().map((a) => a.animationName),
        ))
          if (name) animations.add(name);
        if (task.status.startsWith("completed") || task.status === "failed")
          break;
        await pause(450);
      }
      console.log(
        id,
        h,
        key,
        task.status,
        [...states],
        [...animations],
        Date.now() - t,
      );
      assert.match(task.status, /^completed/);
      const r = await (await p.request.get(url + "/result")).json();
      console.log(
        "review",
        r.review.status,
        r.forecast.length,
        r.analysis.llm_attempts?.map((a) => [a.role, a.outcome]),
        r.simulation?.comparison,
      );
      assert.ok(
        r.forecast.length &&
          Object.values(r.review.evidence.checks).every(Boolean),
      );
      await p.waitForSelector(".forecast-svg");
      await pause(1800);
      if (id === "lte_stress") {
        assert.ok(r.simulation.transfers.length);
        await shot("before");
        await p.getByRole("button", { name: "После", exact: true }).click();
        await shot("after");
        for (const width of [320, 390, 768, 1440]) {
          await p.setViewportSize({ width, height: 900 });
          await pause(400);
          console.log(
            "overflow",
            width,
            await p.evaluate(
              () => document.documentElement.scrollWidth - innerWidth,
            ),
          );
          if (width === 390) await shot("mobile");
        }
      } else if (h !== 60 || id === "city") await shot(id);
      await p.click('nav a[href$="/report"]');
      await p.getByText("Скачать JSON").waitFor();
      if (id === "lte_stress") await shot("report");
      let dl = p.waitForEvent("download");
      await p.getByText("Скачать JSON").click();
      let data = JSON.parse(fs.readFileSync(await (await dl).path(), "utf8"));
      assert.equal(data.task.task_id, key);
      assert.equal(data.result.forecast.length, r.forecast.length);
      assert.deepEqual(data.result.simulation, r.simulation);
      for (const [i, point] of data.result.forecast.entries()) {
        assert.equal(point.station_id, r.forecast[i].station_id);
        assert.equal(
          point.predicted_load_pct,
          r.forecast[i].predicted_load_pct,
        );
        if (id === "city")
          assert.equal(
            point.predicted_volume_mb,
            r.forecast[i].predicted_volume_mb,
          );
      }
      await p.reload({ waitUntil: "networkidle" });
      await p.getByText("Скачать JSON").waitFor();
    }
    await p.click('nav a[href$="/tasks"]');
    await shot("history");
    await p.route("**/api/scenarios", (route) =>
      route.fulfill({ status: 503, json: { detail: "Offline" } }),
    );
    await p.reload({ waitUntil: "networkidle" });
    await shot("error");
    console.log(
      "error visible",
      await p.getByText(/offline|недоступ|ошибк/i).count(),
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e.name, e.message.slice(0, 250));
  process.exitCode = 1;
});
