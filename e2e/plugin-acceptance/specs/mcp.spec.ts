/**
 * E2E-META (suite)
 * Purpose: MCP 文献与数据源 / 联网搜索 related host acceptance journeys.
 * Cases: E2E-MCP-01 ~ E2E-MCP-06, E2E-WEB-01, PLG-MCP-01.
 * Environment: Running WorkSwarm instance (WS_BASE_URL / WS_WS_URL) and its
 *              Python venv (WS_PYTHON) with the mcp package; optional
 *              WS_DATA_DIR for the state.json secret check.
 * Type: real
 * LLM: none (host MCP capability acceptance)
 * MCP: local mock STDIO MCP server (support/mock_mcp_server.py); host OAuth
 *      mock lifecycle runs with support/oauth_mock.py.
 * Credentials: none by default; WS_SEARCH_PROVIDER_KEY is required only for
 *              the paid-search partial assertion in E2E-WEB-01.
 * CostSideEffects: Records created in WorkSwarm (custom MCP, UI state) are
 *                  removed in finally; search setting toggled state is restored.
 *
 * Partial / restricted status is expressed with Playwright tags:
 *   @status:partial + @blocked_by:<WS-ID>  -> expected to fail (test.fail) or
 *                                             explicitly capability-skipped;
 *                                             re-run with `npm run test:partial`.
 *   @status:restricted + @blocked_by:<WS-ID> -> host interface missing; run
 *                                             `npm run test:restricted` for trace.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import type { Page, TestInfo } from "@playwright/test";

import { annotateAndSkip, expect, test } from "../support/fixtures";
import {
  MOCK_MCP_SCRIPT,
  OAUTH_MOCK_SCRIPT,
  WS_DATA_DIR,
  WS_PYTHON,
  deleteCustomQuietly,
  registerAndConnect,
  stateJsonPath,
  stdioConfig,
  uniqueName,
} from "../support/host";

const BASE_TAGS = [
  "@real",
  "@category:e2e",
  "@os:linux",
  "@arch:amd64",
  "@model:none",
  "@tier:l3",
];

const SECRET = "sk-test-e2e-secret-9c1f";

async function openConnectorCreateForm(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByText("扩展", { exact: true }).first().click();
  await page.getByText("我的扩展", { exact: true }).first().click();
  await page.getByText("连接器", { exact: true }).first().click();
  await page.getByText("创建", { exact: true }).first().click();
  await page.getByText("配置连接器", { exact: true }).first().click();
}

async function openAgentSettings(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByText("设置", { exact: true }).first().click();
  await page.getByText("智能体", { exact: true }).first().click();
}

test.describe(
  "E2E-MCP / WEB-01 MCP 文献与数据源",
  { tag: BASE_TAGS },
  () => {
    test("E2E-MCP-01 手动配置 STDIO MCP 并调用返回服务端 nonce", async ({ gw, page }) => {
      const name = uniqueName("e2e-mcp-01");
      const wrapper = path.join(os.tmpdir(), `${name}.sh`);
      fs.writeFileSync(
        wrapper,
        `#!/bin/sh\nexec ${JSON.stringify(WS_PYTHON)} -I ${JSON.stringify(MOCK_MCP_SCRIPT)}\n`,
        { mode: 0o755 },
      );
      try {
        await test.step("手动表单创建并连接 STDIO MCP", async () => {
          await openConnectorCreateForm(page);
          await page.locator('[data-testid="connector-market-register-mcp-name"]').fill(name);
          await page
            .locator('[data-testid="connector-market-register-mcp-command"]')
            .fill(wrapper);
          await page.getByText("确定", { exact: true }).first().click();
          await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
          await expect
            .poll(async () => (await gw.request("mcp.show", { name })).item.connection_state)
            .toBe("connected");
        });
        await test.step("tools discovered and get_nonce returns server nonce", async () => {
          const show = await gw.request("mcp.show", { name });
          expect(show.item.tools.map((t: any) => t.name)).toContain("get_nonce");
          const call = await gw.request("mcp_app.call_tool", {
            server: name,
            tool: "get_nonce",
            arguments: {},
          });
          expect(JSON.stringify(call)).toContain("nonce-mcp-7f3a91");
        });
      } finally {
        await deleteCustomQuietly(gw, name);
        fs.rmSync(wrapper, { force: true });
      }
    });

    test("E2E-MCP-02 Secret MCP 调用生效", async ({ gw }) => {
      const name = uniqueName("e2e-mcp-02");
      try {
        await registerAndConnect(gw, name, { SD_TEST_SECRET: SECRET });
        const call = await gw.request("mcp_app.call_tool", {
          server: name,
          tool: "check_secret",
          arguments: {},
        });
        expect(JSON.stringify(call)).toContain(`secret-ok-${SECRET.length}`);
      } finally {
        await deleteCustomQuietly(gw, name);
      }
    });

    test(
      "E2E-MCP-02 mcp.show 与 state.json 不回显 Secret",
      { tag: ["@status:partial", "@blocked_by:WS-MCP-07"] },
      async ({ gw }, testInfo: TestInfo) => {
        testInfo.annotations.push({
          type: "BLOCKED_BY",
          description: "WS-MCP-07: 自定义 MCP env 在 mcp.show 与 state.json 明文暴露",
        });
        test.fail(
          true,
          "WS-MCP-07: custom MCP env Secret is currently exposed in mcp.show/state.json",
        );
        const name = uniqueName("e2e-mcp-02-secret");
        try {
          await registerAndConnect(gw, name, { SD_TEST_SECRET: SECRET });
          const show = await gw.request("mcp.show", { name });
          expect(JSON.stringify(show)).not.toContain(SECRET);
          const statePath = stateJsonPath();
          if (statePath) {
            expect(fs.readFileSync(statePath, "utf8")).not.toContain(SECRET);
          }
        } finally {
          await deleteCustomQuietly(gw, name);
        }
      },
    );

    test("E2E-MCP-03 删除自定义 MCP 后不再可发现", async ({ gw }) => {
      const name = uniqueName("e2e-mcp-03");
      try {
        await registerAndConnect(gw, name);
        await gw.request("mcp.delete_custom", { name });
        const listed = await gw.request("mcp.list", { filter: "local" });
        const names = (listed.items ?? []).map((item: any) => item.name);
        expect(names).not.toContain(name);
        let showFailed = false;
        try {
          await gw.request("mcp.show", { name });
        } catch {
          showFailed = true;
        }
        expect(showFailed).toBe(true);
      } finally {
        await deleteCustomQuietly(gw, name);
      }
    });

    test(
      "E2E-MCP-03 禁用后工具不再可调用",
      { tag: ["@status:partial", "@blocked_by:WS-MCP-08"] },
      async ({ gw }, testInfo: TestInfo) => {
        testInfo.annotations.push({
          type: "BLOCKED_BY",
          description:
            "WS-MCP-08: command.mcp disable 跳过 reload（skipped reload: already disabled），工具仍可调用",
        });
        test.fail(
          true,
          "WS-MCP-08: disable currently skips reload and the tool remains callable",
        );
        const name = uniqueName("e2e-mcp-03-disable");
        try {
          await registerAndConnect(gw, name);
          const disabled = await gw.request("command.mcp", { action: "disable", name });
          expect(disabled.type).toBe("disabled");
          let rejected = false;
          try {
            const result = await gw.request("mcp_app.call_tool", {
              server: name,
              tool: "get_nonce",
              arguments: {},
            });
            rejected = Boolean(result?.isError) || Boolean(result?.error);
          } catch {
            rejected = true;
          }
          expect(rejected).toBe(true);
        } finally {
          await deleteCustomQuietly(gw, name);
        }
      },
    );

    test("E2E-MCP-04 连接器 JSON 粘贴导入并真实调用", async ({ page, gw }) => {
      const name = uniqueName("e2e-mcp-04");
      try {
        await test.step("paste mcpServers JSON in connector UI", async () => {
          await openConnectorCreateForm(page);
          const config = {
            mcpServers: {
              [name]: { command: WS_PYTHON, args: ["-I", MOCK_MCP_SCRIPT] },
            },
          };
          await page.locator("textarea").first().fill(JSON.stringify(config));
          await page.getByText("确定", { exact: true }).first().click();
          await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
        });
        await test.step("created connector is discoverable and callable", async () => {
          const show = await gw.request("mcp.show", { name });
          expect(show.item.tools.map((t: any) => t.name)).toContain("get_nonce");
          const call = await gw.request("mcp_app.call_tool", {
            server: name,
            tool: "get_nonce",
            arguments: {},
          });
          expect(JSON.stringify(call)).toContain("nonce-mcp-7f3a91");
        });
      } finally {
        await deleteCustomQuietly(gw, name);
      }
    });

    test(
      "E2E-MCP-04 批量 JSON 导入、无效条目草稿重试与一键启停",
      { tag: ["@status:partial", "@blocked_by:WS-MCP-01"] },
      async ({}, testInfo: TestInfo) => {
        annotateAndSkip(
          testInfo,
          "CAPABILITY_NOT_PRESENT",
          "WS-MCP-01: 当前宿主前端「添加 JSON 代码」只解析 mcpServers 第一个条目，无批量导入/无效条目草稿重试/我的 MCP 一键启停；补齐后替换此 skip 为断言",
        );
      },
    );

    test("E2E-MCP-05 本机模拟 OAuth 授权生命周期", async ({}, testInfo: TestInfo) => {
      if (!fs.existsSync(WS_PYTHON)) {
        annotateAndSkip(testInfo, "BLOCKED", `WS_PYTHON not found: ${WS_PYTHON}`);
      }
      const tempData = fs.mkdtempSync(path.join(os.tmpdir(), "sd-oauth-e2e-"));
      try {
        const output = execFileSync(WS_PYTHON, [OAUTH_MOCK_SCRIPT], {
          encoding: "utf8",
          timeout: 60_000,
          env: { ...process.env, JIUWENSWARM_DATA_DIR: tempData },
        });
        expect(output).toContain("RESULT: PASS");
      } finally {
        fs.rmSync(tempData, { recursive: true, force: true });
      }
    });

    test(
      "E2E-MCP-06 来源优先级与会话中配置续接",
      { tag: ["@status:restricted", "@blocked_by:WS-MCP-02"] },
      async ({}, testInfo: TestInfo) => {
        annotateAndSkip(
          testInfo,
          "CAPABILITY_NOT_PRESENT",
          "WS-MCP-02: 宿主 mcp.list 仅全局列表，无项目覆盖/会话显式来源读取接口",
        );
      },
    );

    test("PLG-MCP-01 三个 MCP 服务注册、发现和工具数量", async ({ gw }) => {
      const expected: Record<string, number> = {
        sdresearch: 7,
        sdliterature: 5,
        sdsources: 40,
      };
      for (const [name, count] of Object.entries(expected)) {
        // MCP services reconnect lazily after a host restart; poll until tools load.
        await expect
          .poll(
            async () => {
              const show = await gw.request("mcp.show", { name });
              return {
                state: show.item.connection_state,
                tools: (show.item.tools || []).length,
              };
            },
            { timeout: 30_000 },
          )
          .toEqual({ state: "connected", tools: count });
        const show = await gw.request("mcp.show", { name });
        expect(show.item.tools.length).toBe(count);
        if (name === "sdsources") {
          const names = show.item.tools.map((t: any) => t.name);
          expect(names).toContain("europe-pmc_search");
          expect(names).toContain("europe-pmc_prepare_paper_download");
          expect(names).not.toContain("europe_pmc_search");
        }
      }
    });

    test("E2E-WEB-01 免费搜索开关持久化与密钥输入脱敏", async ({ page }) => {
      await openAgentSettings(page);
      const ddg = page.locator('button[aria-label="DuckDuckGo 搜索"]').first();
      const initial = await ddg.getAttribute("aria-checked");
      const flipped = initial === "true" ? "false" : "true";
      try {
        await test.step("toggle DuckDuckGo and verify reload persistence", async () => {
          await ddg.click();
          await expect(ddg).toHaveAttribute("aria-checked", flipped);
          // The settings write is asynchronous; let it settle before reloading.
          await page.waitForTimeout(1000);
          await page.reload();
          await openAgentSettings(page);
          await expect(
            page.locator('button[aria-label="DuckDuckGo 搜索"]').first(),
          ).toHaveAttribute("aria-checked", flipped);
        });
        await test.step("provider key dialog uses password input", async () => {
          await page.getByText("配置", { exact: true }).first().click();
          const passwordInput = page.locator('input[type="password"]').first();
          await expect(passwordInput).toBeVisible();
          await page.getByText("取消", { exact: true }).first().click();
        });
      } finally {
        await page.reload();
        await openAgentSettings(page);
        const current = page.locator('button[aria-label="DuckDuckGo 搜索"]').first();
        if ((await current.getAttribute("aria-checked")) !== initial) {
          await current.click();
          await expect(current).toHaveAttribute("aria-checked", initial ?? "false");
        }
      }
    });

    test(
      "E2E-WEB-01 付费搜索源检索与失败回退",
      { tag: ["@status:partial", "@external:paid-key"] },
      async ({}, testInfo: TestInfo) => {
        if (!process.env.WS_SEARCH_PROVIDER_KEY) {
          annotateAndSkip(
            testInfo,
            "BLOCKED",
            "需要提供付费搜索源 API Key（WS_SEARCH_PROVIDER_KEY）及联网搜索引用方证据；当前无付费 Key，E2E-WEB-01 记为部分通过",
          );
        }
        annotateAndSkip(
          testInfo,
          "CAPABILITY_NOT_PRESENT",
          "付费搜索源配置/实际检索与拒绝回退自动化断言待接入（已有 WS_SEARCH_PROVIDER_KEY 时继续补全）",
        );
      },
    );
  },
);
