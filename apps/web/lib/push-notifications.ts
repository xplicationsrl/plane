/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { PushNotificationService } from "@/services/push-notification.service";

const SERVICE_WORKER_URL = "/sw.js";

const pushNotificationService = new PushNotificationService();

export type TPushSupport = "supported" | "unsupported" | "ios-install-required";

export function getPushSupport(): TPushSupport {
  const isIOS =
    /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    // iPadOS reports a desktop Safari user agent
    (navigator.userAgent.includes("Macintosh") && navigator.maxTouchPoints > 1);
  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true;

  // iOS only exposes Web Push to web apps added to the Home Screen
  if (isIOS && !isStandalone) return "ios-install-required";
  if (!window.isSecureContext) return "unsupported";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window))
    return "unsupported";
  return "supported";
}

function decodePublicKey(key: string): Uint8Array<ArrayBuffer> {
  const base64 = (key + "=".repeat((4 - (key.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = window.atob(base64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

function hasSameKey(subscription: PushSubscription, key: Uint8Array): boolean {
  const current = subscription.options.applicationServerKey;
  if (!current) return true;
  const bytes = new Uint8Array(current);
  return bytes.length === key.length && bytes.every((value, index) => value === key[index]);
}

export async function getPushSubscription(): Promise<PushSubscription | null> {
  if (!("serviceWorker" in navigator)) return null;
  const registration = await navigator.serviceWorker.getRegistration("/");
  return (await registration?.pushManager?.getSubscription()) ?? null;
}

/**
 * Subscribes this device. The notification permission must already be granted:
 * Safari only shows the permission prompt directly from a user gesture, so the
 * caller requests it before doing any other async work.
 */
export async function enablePush(publicKey: string): Promise<void> {
  const key = decodePublicKey(publicKey);
  await navigator.serviceWorker.register(SERVICE_WORKER_URL);
  const registration = await navigator.serviceWorker.ready;

  let subscription = await registration.pushManager.getSubscription();
  // a subscription made with rotated VAPID keys can no longer be delivered to
  if (subscription && !hasSameKey(subscription, key)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });

  try {
    await pushNotificationService.subscribe(subscription.toJSON());
  } catch (error) {
    await subscription.unsubscribe();
    throw error;
  }
}

export async function disablePush(): Promise<void> {
  const subscription = await getPushSubscription();
  if (!subscription) return;
  // unsubscribe locally first, so the device goes quiet even if the API call fails
  await subscription.unsubscribe();
  await pushNotificationService.unsubscribe(subscription.endpoint);
}

/** Best effort cleanup before signing out, so the next person on this device gets nothing. */
export async function disablePushOnSignOut(): Promise<void> {
  await Promise.race([
    disablePush().catch(() => undefined),
    new Promise<void>((resolve) => {
      setTimeout(resolve, 2000);
    }),
  ]);
}
