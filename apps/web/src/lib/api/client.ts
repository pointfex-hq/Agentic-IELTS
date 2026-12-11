import createClient from "openapi-fetch";
import type { paths } from "./schema";
/** Browser client. The Next proxy adds the httpOnly access cookie server-side. */
export const apiClient = createClient<paths>({ baseUrl: "/api/proxy" });
