import { expect, test as base } from "@playwright/test";

// Mỗi bài dùng fixture này chạy trong một phiên làm việc trống tạo riêng cho nó, rồi xóa phiên
// khi xong. E2E chạy trên container chính (R8), nơi phiên mặc định có thể đang chứa dữ liệu của
// người dùng (kể cả đúng các tệp mẫu): trước đây các bài phải bỏ qua khi tệp mẫu đã có sẵn nên
// luồng chính không được kiểm. Phiên riêng vừa không đụng dữ liệu người dùng, vừa luôn kiểm được.
//
// - `request`: mọi lời gọi API gửi kèm header X-Workspace-Id của phiên riêng.
// - `page`: giao diện mở sẵn phiên riêng (ghi mã phiên vào localStorage như bộ chọn phiên làm).

const STORAGE_KEY = "studio.workspace"; // trùng khóa trong src/workspace.ts

export const test = base.extend<{ workspaceId: string }>({
  workspaceId: async ({ playwright, baseURL }, provide, testInfo) => {
    const admin = await playwright.request.newContext({ baseURL });
    const reply = await admin.post("/api/workspaces", {
      data: { name: `E2E ${testInfo.project.name} ${Date.now()}` },
    });
    expect(reply.status()).toBe(201);
    const { id } = (await reply.json()) as { id: string };
    try {
      await provide(id);
    } finally {
      // Phiên đang có việc chạy nền (đối soát, đọc tệp) thì chưa xóa được (409): chờ rồi thử lại.
      for (let attempt = 0; attempt < 30; attempt += 1) {
        const removed = await admin.delete(`/api/workspaces/${id}`);
        if (removed.status() !== 409) break;
        await new Promise((resolve) => setTimeout(resolve, 1_000));
      }
      await admin.dispose();
    }
  },
  request: async ({ playwright, baseURL, workspaceId }, provide) => {
    const context = await playwright.request.newContext({
      baseURL,
      extraHTTPHeaders: { "X-Workspace-Id": workspaceId },
    });
    await provide(context);
    await context.dispose();
  },
  page: async ({ page, workspaceId }, provide) => {
    await page.addInitScript(
      ([key, id]) => window.localStorage.setItem(key, id),
      [STORAGE_KEY, workspaceId] as const,
    );
    await provide(page);
  },
});

export { expect };
