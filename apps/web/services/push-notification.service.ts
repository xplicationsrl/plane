/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
// services
import { APIService } from "@/services/api.service";

export type TPushNotificationConfig = {
  enabled: boolean;
  public_key: string | null;
};

export class PushNotificationService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async getConfig(): Promise<TPushNotificationConfig> {
    return this.get("/api/users/me/push-subscriptions/")
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async subscribe(subscription: PushSubscriptionJSON): Promise<void> {
    return this.post("/api/users/me/push-subscriptions/", {
      endpoint: subscription.endpoint,
      keys: subscription.keys,
    })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async unsubscribe(endpoint: string): Promise<void> {
    return this.delete("/api/users/me/push-subscriptions/", { endpoint })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async sendTest(endpoint: string): Promise<void> {
    return this.post("/api/users/me/push-subscriptions/test/", { endpoint })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
