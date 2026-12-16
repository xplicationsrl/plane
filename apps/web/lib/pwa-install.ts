/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * Tracks whether the app can be installed as a PWA.
 *
 * Imported from the client entry: Chromium fires `beforeinstallprompt` once, early
 * in the page's life, usually before any lazily loaded component has mounted.
 */

type TBeforeInstallPromptEvent = Event & {
  prompt: () => Promise<{ outcome: "accepted" | "dismissed" }>;
};

/** How this browser can install the app, or null if there is nothing to suggest. */
export type TInstallMethod = "prompt" | "ios" | "macos-safari" | null;

const DISMISSED_KEY = "pwa_install_prompt_dismissed";

let deferredPrompt: TBeforeInstallPromptEvent | null = null;
let installed = false;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

function isDismissed(): boolean {
  try {
    return window.localStorage.getItem(DISMISSED_KEY) === "true";
  } catch {
    return false;
  }
}

let dismissed = false;

if (typeof window !== "undefined") {
  dismissed = isDismissed();

  window.addEventListener("beforeinstallprompt", (event) => {
    // once our suggestion is dismissed, leave the browser's own install UI alone
    if (dismissed) return;
    event.preventDefault();
    deferredPrompt = event as TBeforeInstallPromptEvent;
    emit();
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    installed = true;
    emit();
  });
}

export function getInstallMethod(): TInstallMethod {
  if (typeof window === "undefined" || dismissed || installed) return null;

  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true;
  if (isStandalone) return null;

  if (deferredPrompt) return "prompt";

  const ua = navigator.userAgent;
  // iPadOS reports a desktop Safari user agent
  if (/iPad|iPhone|iPod/.test(ua) || (ua.includes("Macintosh") && navigator.maxTouchPoints > 1)) return "ios";
  if (ua.includes("Macintosh") && /Version\/.+Safari/.test(ua) && !/Chrome|Chromium|Edg|OPR|Firefox/.test(ua))
    return "macos-safari";
  return null;
}

export function subscribeToInstallMethod(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function dismissInstallSuggestion(): void {
  dismissed = true;
  deferredPrompt = null;
  try {
    window.localStorage.setItem(DISMISSED_KEY, "true");
  } catch {
    // storage unavailable: hidden until the next reload
  }
  emit();
}

export async function promptInstall(): Promise<void> {
  const event = deferredPrompt;
  if (!event) return;
  // the event can only be used once
  deferredPrompt = null;
  try {
    await event.prompt();
  } finally {
    emit();
  }
}
