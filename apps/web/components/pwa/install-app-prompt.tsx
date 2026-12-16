/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useSyncExternalStore } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { CloseOutline } from "@makeplane/propel/icons";
// lib
import { dismissInstallSuggestion, getInstallMethod, promptInstall, subscribeToInstallMethod } from "@/lib/pwa-install";

const DESCRIPTION_KEYS = {
  prompt: "common.pwa_install.description",
  ios: "common.pwa_install.ios",
  "macos-safari": "common.pwa_install.macos_safari",
} as const;

export function InstallAppPrompt() {
  const { t } = useTranslation();
  const method = useSyncExternalStore(subscribeToInstallMethod, getInstallMethod, () => null);

  if (!method) return null;

  return (
    <aside
      aria-labelledby="pwa-install-title"
      className="shadow-lg fixed inset-x-4 bottom-[calc(1rem+env(safe-area-inset-bottom))] z-[25] rounded-lg border border-subtle bg-surface-1 p-4 sm:left-auto sm:w-80"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <img src="/icons/icon-192x192.png" alt="" className="size-10 flex-shrink-0 rounded-md" />
          <div className="min-w-0">
            <h2 id="pwa-install-title" className="text-13 font-medium text-primary">
              {t("common.pwa_install.title")}
            </h2>
            <p className="mt-1 text-12 text-secondary">{t(DESCRIPTION_KEYS[method])}</p>
          </div>
        </div>
        <IconButton
          variant="ghost"
          size="xs"
          icon={<Icon icon={CloseOutline} />}
          onClick={dismissInstallSuggestion}
          aria-label={t("common.pwa_install.dismiss")}
        />
      </div>
      {method === "prompt" && (
        <div className="mt-3 flex justify-end">
          <Button
            variant="primary"
            size="sm"
            stretch="auto"
            label={t("common.pwa_install.install")}
            onClick={() => void promptInstall()}
          />
        </div>
      )}
    </aside>
  );
}
