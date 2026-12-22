import { test as base, expect, type TestInfo } from "@playwright/test";

import { GatewayClient } from "./host.js";

type Fixtures = {
  gw: GatewayClient;
};

export const test = base.extend<Fixtures>({
  gw: async ({}, use, testInfo: TestInfo) => {
    let client: GatewayClient;
    try {
      client = await GatewayClient.connect();
    } catch (error) {
      const message = `WorkSwarm gateway unavailable: ${(error as Error).message}`;
      testInfo.annotations.push({ type: "BLOCKED", description: message });
      testInfo.skip(true, message);
      throw error;
    }
    try {
      await use(client);
    } finally {
      client.close();
    }
  },
});

export { expect };

export function annotateAndSkip(testInfo: TestInfo, type: string, reason: string): never {
  testInfo.annotations.push({ type, description: reason });
  testInfo.skip(true, reason);
  throw new Error(reason);
}
