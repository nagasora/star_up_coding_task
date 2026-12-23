import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

Object.defineProperties(HTMLDialogElement.prototype, {
  showModal: { configurable: true, value: function (this: HTMLDialogElement): void { this.open = true; this.querySelector<HTMLElement>("button, input, select, textarea")?.focus(); } },
  close: { configurable: true, value: function (this: HTMLDialogElement): void { this.open = false; } },
});
