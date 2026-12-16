/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import { Switch } from "@makeplane/propel/components/switch";
// components
import { SettingsControlItem } from "@/components/settings/control-item";
import { ProfileSettingsHeading } from "@/components/settings/profile/heading";
// lib
import { disablePush, enablePush, getPushSubscription, getPushSupport } from "@/lib/push-notifications";
// services
import { PushNotificationService } from "@/services/push-notification.service";

const pushNotificationService = new PushNotificationService();

export function PushNotificationSettings() {
  const { t } = useTranslation();
  const [isSubscribed, setIsSubscribed] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [permission, setPermission] = useState<NotificationPermission>(() =>
    "Notification" in window ? Notification.permission : "default"
  );
  const { data: config } = useSWR("PUSH_NOTIFICATION_CONFIG", () => pushNotificationService.getConfig());

  useEffect(() => {
    let cancelled = false;
    getPushSubscription()
      .then((subscription) => {
        if (!cancelled) setIsSubscribed(!!subscription && Notification.permission === "granted");
        return undefined;
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  if (!config) return null;

  const support = getPushSupport();
  const unavailableReason = !config.enabled
    ? t("account_settings.notifications.push.not_configured")
    : support === "ios-install-required"
      ? t("account_settings.notifications.push.ios_install")
      : support === "unsupported"
        ? t("account_settings.notifications.push.unsupported")
        : permission === "denied"
          ? t("account_settings.notifications.push.denied")
          : null;

  const handleToggle = async (value: boolean) => {
    setIsBusy(true);
    try {
      if (value) {
        // must be the first async call: Safari requires the user gesture
        const result = await Notification.requestPermission();
        setPermission(result);
        if (result !== "granted" || !config.public_key) return;
        await enablePush(config.public_key);
      } else {
        await disablePush();
      }
      setIsSubscribed(value);
    } catch (_error) {
      setIsSubscribed(!!(await getPushSubscription().catch(() => null)));
      setToast({
        type: "error",
        title: t("error"),
        message: t("account_settings.notifications.push.update_failed"),
      });
    } finally {
      setIsBusy(false);
    }
  };

  const handleTest = async () => {
    setIsBusy(true);
    try {
      const subscription = await getPushSubscription();
      if (!subscription) throw new Error("No push subscription");
      await pushNotificationService.sendTest(subscription.endpoint);
      setToast({
        type: "success",
        title: t("success"),
        message: t("account_settings.notifications.push.test_sent"),
      });
    } catch (_error) {
      setToast({
        type: "error",
        title: t("error"),
        message: t("account_settings.notifications.push.test_failed"),
      });
    } finally {
      setIsBusy(false);
    }
  };

  return (
    <div className="mt-10">
      <ProfileSettingsHeading
        title={t("account_settings.notifications.push.heading")}
        description={t("account_settings.notifications.push.description")}
      />
      <div className="mt-7 flex flex-col gap-y-1">
        <SettingsControlItem
          title={t("account_settings.notifications.push.toggle_title")}
          description={unavailableReason ?? t("account_settings.notifications.push.toggle_description")}
          control={
            <Switch
              size="sm"
              checked={isSubscribed}
              // turning it off stays possible even when turning it on is not
              disabled={isBusy || (!!unavailableReason && !isSubscribed)}
              onCheckedChange={(value) => void handleToggle(value)}
              aria-label={t("account_settings.notifications.push.toggle_title")}
            />
          }
        />
        {isSubscribed && !unavailableReason && (
          <div>
            <button
              type="button"
              className="text-13 font-medium text-accent-primary hover:underline disabled:opacity-60"
              disabled={isBusy}
              onClick={() => void handleTest()}
            >
              {t("account_settings.notifications.push.send_test")}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
