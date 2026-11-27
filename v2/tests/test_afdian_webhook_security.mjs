import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import modWorker from "../tools/cloudflare_r2_mod_mirror_worker/worker.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

function fakeDatabase() {
  const calls = [];
  return {
    calls,
    prepare(sql) {
      const call = { sql, params: [] };
      calls.push(call);
      return {
        bind(...params) {
          call.params = params;
          return this;
        },
        async first() {
          return null;
        },
        async run() {
          return { success: true, meta: { changes: 1 } };
        },
      };
    },
  };
}

function order(planId, orderId = "202607240001") {
  return {
    out_trade_no: orderId,
    plan_id: planId,
    user_id: "afdian-test-user",
    status: 2,
    month: 1,
    total_amount: "5.00",
  };
}

function payload(value) {
  return { data: { data: { order: value } } };
}

function environment(database, overrides = {}) {
  return {
    MOD_DB: database,
    AFDIAN_USER_ID: "afdian-developer-user",
    AFDIAN_API_TOKEN: "api-token-for-tests",
    AFDIAN_GATEWAY_SECRET: "gateway-to-mod-secret",
    AFDIAN_GATEWAY_MAX_SKEW_SECONDS: 300,
    AFDIAN_PLAN_MAP: JSON.stringify({
      "mod-plan": { tier: "paid", days_per_month: 31 },
    }),
    AFDIAN_CLAIM_MAX_REQUESTS_PER_MINUTE: 0,
    ...overrides,
  };
}

async function hmac(secret, timestamp, body) {
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = new Uint8Array(
    await crypto.subtle.sign("HMAC", key, encoder.encode(`${timestamp}.${body}`)),
  );
  return Buffer.from(signature).toString("base64url");
}

async function gatewayRequest(value, options = {}) {
  const body = JSON.stringify(payload(value));
  const timestamp = String(options.timestamp || Math.floor(Date.now() / 1000));
  const secret = options.secret || "gateway-to-mod-secret";
  const signature = options.signature || (await hmac(secret, timestamp, body));
  return new Request("https://mod.example.test/afdian/webhook", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-onion-webhook-gateway": "afdian-v1",
      "x-onion-gateway-service": "mod",
      "x-onion-gateway-timestamp": timestamp,
      "x-onion-gateway-signature": `v1=${signature}`,
    },
    body,
  });
}

function mockAfdianQuery(queriedOrder) {
  globalThis.fetch = async (url) => {
    assert.equal(String(url), "https://ifdian.net/api/open/query-order");
    return Response.json({ ec: 200, data: { list: [queriedOrder] } });
  };
}

test("Mod Worker 拒绝错误的网关 HMAC", async () => {
  const database = fakeDatabase();
  let queried = false;
  globalThis.fetch = async () => {
    queried = true;
    return Response.json({ ec: 200, data: { list: [] } });
  };
  const request = await gatewayRequest(order("mod-plan"), { signature: "invalid-signature" });
  const response = await modWorker.fetch(request, environment(database));
  assert.equal(response.status, 403);
  assert.equal(queried, false);
  assert.equal(database.calls.length, 0);
});

test("Mod Worker 拒绝过期的网关签名", async () => {
  const database = fakeDatabase();
  const request = await gatewayRequest(order("mod-plan"), {
    timestamp: Math.floor(Date.now() / 1000) - 600,
  });
  const response = await modWorker.fetch(request, environment(database));
  assert.equal(response.status, 403);
  assert.equal(database.calls.length, 0);
});

test("权威查询返回助手套餐时 Mod Worker 不授予权限", async () => {
  const database = fakeDatabase();
  const webhookOrder = order("mod-plan");
  mockAfdianQuery({ ...webhookOrder, plan_id: "creator-plan" });
  const request = await gatewayRequest(webhookOrder);
  const response = await modWorker.fetch(request, environment(database));
  const result = await response.json();
  assert.equal(response.status, 200);
  assert.match(result.em, /plan not allowed/u);
  assert.equal(database.calls.length, 0);
});

test("权威查询返回允许的 Mod 套餐时记录订单", async () => {
  const database = fakeDatabase();
  const webhookOrder = order("mod-plan");
  mockAfdianQuery(webhookOrder);
  const request = await gatewayRequest(webhookOrder);
  const response = await modWorker.fetch(request, environment(database));
  const result = await response.json();
  assert.equal(response.status, 200);
  assert.equal(result.data.message, "order_recorded");
  assert.ok(database.calls.some((call) => call.sql.includes("INSERT INTO afdian_orders")));
});

test("切换期间仍可使用旧的爱发电直连 Secret", async () => {
  const database = fakeDatabase();
  const webhookOrder = order("mod-plan");
  mockAfdianQuery(webhookOrder);
  const request = new Request("https://mod.example.test/afdian/webhook?secret=legacy-direct-secret", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload(webhookOrder)),
  });
  const response = await modWorker.fetch(
    request,
    environment(database, { AFDIAN_WEBHOOK_SECRET: "legacy-direct-secret" }),
  );
  const result = await response.json();
  assert.equal(response.status, 200);
  assert.equal(result.data.message, "order_recorded");
});

test("未配置任何 Webhook Secret 时安全关闭入口", async () => {
  const database = fakeDatabase();
  const request = new Request("https://mod.example.test/afdian/webhook", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload(order("mod-plan"))),
  });
  const response = await modWorker.fetch(
    request,
    environment(database, { AFDIAN_GATEWAY_SECRET: "", AFDIAN_WEBHOOK_SECRET: "" }),
  );
  assert.equal(response.status, 503);
  assert.equal(database.calls.length, 0);
});

test("领取接口同样拒绝非 Mod 套餐", async () => {
  const database = fakeDatabase();
  const queriedOrder = order("creator-plan");
  mockAfdianQuery(queriedOrder);
  const request = new Request("https://mod.example.test/afdian/claim", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ order_id: queriedOrder.out_trade_no }),
  });
  const response = await modWorker.fetch(request, environment(database));
  const result = await response.json();
  assert.equal(response.status, 403);
  assert.equal(result.error, "afdian_plan_not_allowed");
  assert.equal(database.calls.length, 0);
});
