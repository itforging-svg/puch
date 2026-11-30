import { DurableObject } from "cloudflare:workers";

const PORT = 8080;
const INACTIVITY_TIMEOUT_MS = 10 * 60 * 1000;

export class AttendanceDashboardContainer extends DurableObject {
  starting;

  constructor(ctx, env) {
    super(ctx, env);
    if (ctx.container.running) {
      void ctx.blockConcurrencyWhile(() =>
        ctx.container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS),
      );
    }
  }

  async fetch(request) {
    if (!this.env.DATABASE_URL || !this.env.SECRET_KEY) {
      return new Response("Worker secrets are not configured.", { status: 503 });
    }

    this.starting ??= this.startAndWaitForPort().finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    return this.ctx.container.getTcpPort(PORT).fetch(forwarded);
  }

  async startAndWaitForPort() {
    const container = this.ctx.container;
    if (!container.running) {
      container.start({
        image: container.images.base,
        instance: "lite",
        enableInternet: true,
        env: {
          APP_ENV: "production",
          DATABASE_URL: this.env.DATABASE_URL,
          SECRET_KEY: this.env.SECRET_KEY,
          PORT: String(PORT),
        },
      });
    }

    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);
    const port = container.getTcpPort(PORT);
    for (let attempt = 0; attempt < 100; attempt++) {
      try {
        const response = await port.fetch("http://container/health", {
          signal: AbortSignal.timeout(1000),
        });
        await response.body?.cancel();
        if (response.ok) return;
      } catch {
        // The server may still be starting; retry the readiness check.
      }
      await scheduler.wait(200);
    }
    throw new Error("Attendance dashboard container did not become ready.");
  }
}

export default {
  fetch(request, env) {
    if (!env.DATABASE_URL || !env.SECRET_KEY) {
      return new Response("Worker secrets are not configured.", { status: 503 });
    }
    return env.DASHBOARD.getByName("attendance-dashboard").fetch(request);
  },
};
