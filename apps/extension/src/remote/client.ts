import { GatewayClient } from "@sniffcast/shared";

/** Same-origin HTTP client for the LAN web remote served by the gateway. */
export const remoteApi = new GatewayClient("");
