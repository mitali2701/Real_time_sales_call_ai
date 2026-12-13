import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DemoStatusBanner } from "./DemoStatusBanner";

describe("DemoStatusBanner", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders sleeping notice and deterministic fallback AI mode in demo mode", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "ready",
          database: "ok",
          model_adapter: "deterministic_fallback",
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );

    render(<DemoStatusBanner demoMode />);

    expect(screen.getByRole("status")).toHaveTextContent(/may sleep when idle/i);
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(
        /AI mode: Deterministic rule-based fallback active/i,
      );
    });
    expect(screen.getByRole("status")).toHaveTextContent("/ready: ready");
  });

  it("stays hidden outside demo mode when /ready is absent or primary AI is healthy", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "ready",
          database: "ok",
          model_adapter: "ollama_primary",
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );

    const { container } = render(<DemoStatusBanner demoMode={false} />);
    await waitFor(() => {
      expect(container).toBeEmptyDOMElement();
    });
  });

  it("retries transient null /ready responses in demoMode while cold-starting backend wakes up", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Gateway timeout"))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: "ready",
            database: "ok",
            model_adapter: "deterministic_fallback",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
      );

    render(<DemoStatusBanner demoMode retryIntervalMs={10} />);

    expect(screen.getByRole("status")).toHaveTextContent(/Waking free-tier backend/i);
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("/ready: ready");
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });
});
