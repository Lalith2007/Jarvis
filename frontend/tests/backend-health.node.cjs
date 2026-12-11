const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { isJarvisBackend } = require("../electron/backend-health.cjs");

const origin = "http://127.0.0.1:18080";
const identity = { status: "ok", service: "jarvis-backend", protocol: 1 };

for (const reply of [{ status: "ok" }, { ...identity, protocol: 2 }]) {
  test(`rejects unexpected health payload: ${JSON.stringify(reply)}`, async () => {
    let calls = 0;
    assert.equal(await isJarvisBackend(origin, "fixture", async (_url, opts) => {
      calls++;
      assert.equal(opts.headers, undefined);
      return Response.json(reply);
    }), false);
    assert.equal(calls, 1);
  });
}

for (const status of [200, 401]) {
  test(`authenticated probe status ${status}`, async () => {
    const calls = [];
    const result = await isJarvisBackend(origin, "fixture", async (url, opts) => {
      calls.push([url, opts.headers?.Authorization]);
      assert.equal(opts.redirect, "error");
      return Response.json(identity, { status: opts.headers ? status : 200 });
    });
    assert.deepEqual(calls, [
      [`${origin}/api/system/health`, undefined],
      [`${origin}/api/system/ready`, "Bearer fixture"],
    ]);
    assert.equal(result, status === 200);
  });
}

test("rejects an invalid port configuration", () => {
  const run = spawnSync(process.execPath, ["-e", "require('../electron/config.cjs')"], {
    cwd: __dirname, env: { ...process.env, JARVIS_BACKEND_PORT: "65536" },
  });
  assert.equal(run.status, 1);
  assert.match(String(run.stderr), /JARVIS_BACKEND_PORT must be an integer/);
});

test("uses the configured loopback port", () => {
  const run = spawnSync(process.execPath, ["-e", "console.log(require('../electron/config.cjs').FrontendConfig.API_BASE)"], {
    cwd: __dirname, env: { ...process.env, JARVIS_BACKEND_PORT: "18080" },
  });
  assert.equal(run.status, 0);
  assert.equal(String(run.stdout).trim(), `${origin}/api`);
});
