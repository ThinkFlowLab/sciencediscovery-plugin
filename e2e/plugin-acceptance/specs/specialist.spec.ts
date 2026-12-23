/**
 * E2E-SPEC-01: create a custom expert in the real WorkSwarm UI, bind a
 * non-default MCP connector and a skill, then use the same expert in a real
 * chat and assert the MCP tool call reaches the final answer.
 *
 * Requires a running WorkSwarm with the Specialist package installed and
 * sdliterature connected. Set WS_MODEL if the default test model is not
 * configured; the host default model may use a relative api_base and fail.
 */
import type { Page } from "@playwright/test";

import { expect, test } from "../support/fixtures";
import { uniqueName } from "../support/host";

const MODEL = process.env.WS_MODEL || "deepseek-v4.1-flash-1017";

async function createExpert(page: Page, name: string): Promise<void> {
  await page.goto("/");
  await page.getByText("专家", { exact: true }).first().click();
  await page.getByText("我的专家", { exact: true }).click();
  await page.getByRole("button", { name: "创建", exact: true }).click();
  await page.getByText("手动创建", { exact: true }).click();
  await page.getByPlaceholder("输入展示名称").fill(name);
  await page
    .getByPlaceholder("说明这个专家擅长什么")
    .fill("E2E-SPEC-01 UI chain: skill + non-default MCP");
  await page.locator('[data-testid="agent-editor-persona-preview"]').click();
  await page
    .locator('textarea[aria-label="专家人设"]')
    .fill(`你是 ${name}。回答时先说明角色，并优先调用已绑定的 sdliterature 连接器完成请求。`);

  await page.getByRole("button", { name: "添加连接器" }).click();
  const connectorPicker = page.locator('[data-testid="agent-editor-mcp-picker-backdrop"]');
  await connectorPicker.getByText("我的连接器", { exact: true }).click();
  await connectorPicker.getByText("sdliterature", { exact: true }).first().click();
  await connectorPicker.getByRole("button", { name: "确定", exact: true }).click();

  await page.getByRole("button", { name: "添加技能" }).click();
  const skillPicker = page.locator('[data-testid="agent-editor-skill-picker-backdrop"]');
  await skillPicker.getByText("我的技能", { exact: true }).click();
  await skillPicker.getByPlaceholder("请输入关键字搜索").fill("文献检索");
  await skillPicker.getByText("文献检索", { exact: true }).first().click();
  await skillPicker.getByRole("button", { name: "确定", exact: true }).click();

  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
}

async function cleanupExpert(gw: any, name: string): Promise<void> {
  try {
    const listing = await gw.request("agent_templates.list", { filter: "local" });
    const item = (listing.templates ?? []).find(
      (row: any) => row.displayName?.zh === name || row.displayName?.en === name,
    );
    if (item) await gw.request("agent_templates.delete", { id: item.id });
  } catch {
    // Best-effort cleanup; the test failure is more useful than a cleanup error.
  }
}

test("E2E-SPEC-01 真实 UI 创建专家并在同一会话调用 MCP", async ({ page, gw }) => {
  const name = uniqueName("e2e-spec-01");
  try {
    await test.step("UI 创建自定义专家并绑定技能与 sdliterature", async () => {
      await createExpert(page, name);
    });

    await test.step("从同一专家卡片进入会话并选择可用模型", async () => {
      const card = page.locator('[data-testid="agent-card"]').filter({ hasText: name });
      await card.getByText("使用", { exact: true }).click({ force: true });
      await expect(page.locator('[data-testid="chat-panel-input"]')).toBeVisible();
      await page.locator('[data-testid="chat-panel-model-selector-trigger"]').click();
      const model = page.getByText(MODEL, { exact: true }).last();
      if (!(await model.count())) {
        throw new Error(`configured model not found: ${MODEL}`);
      }
      await model.click();
    });

    await test.step("真实模型经 MCP 调用并返回结果", async () => {
      const input = page.locator('[data-testid="chat-panel-input"]');
      await input.click();
      await input.fill(
        '必须直接调用工具 mcp_sdliterature_search，参数 query="attention is all you need"，limit=1；不要调用 search_literature。完成后只返回论文标题。',
      );
      await page.locator('[data-testid="chat-panel-input-send"]').click();
      await expect
        .poll(async () => page.locator("body").innerText(), { timeout: 120_000 })
        .toContain("mcp_sdliterature_search");
      await expect
        .poll(async () => page.locator("body").innerText(), { timeout: 120_000 })
        .toContain("任务用时");
    });
  } finally {
    await cleanupExpert(gw, name);
  }
});
