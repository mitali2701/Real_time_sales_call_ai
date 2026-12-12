import { type ProxyContext, proxyToApi } from "../_proxy";

export function onRequest(context: ProxyContext): Promise<Response> {
  return proxyToApi(context);
}
