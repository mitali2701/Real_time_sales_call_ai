import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useMemo } from "react";
import { ApiError } from "../../api/client";
import {
  fetchCurrentUser,
  loginWithPassword,
  logoutAllSessions,
  logoutSession,
  switchActiveOrg,
  verifyMfaChallenge,
} from "../../api/endpoints";
import type { LoginIn, MeOut, SessionOut } from "../../api/types";
import { clearCsrfToken } from "../../lib/csrf";
import { AuthContext, type AuthContextValue } from "./auth-context";

const CURRENT_USER_KEY = ["auth", "me"] as const;

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  const meQuery = useQuery<MeOut | null>({
    queryKey: CURRENT_USER_KEY,
    queryFn: async () => {
      try {
        return await fetchCurrentUser();
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 || (err.status === 403 && err.problemType.endsWith("/mfa-required")))
        ) {
          clearCsrfToken();
          return null;
        }
        throw err;
      }
    },
    retry: false,
    staleTime: 60_000,
  });

  const refreshUser = useCallback(async (): Promise<MeOut | null> => {
    try {
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return me;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearCsrfToken();
        queryClient.setQueryData(CURRENT_USER_KEY, null);
        return null;
      }
      throw err;
    }
  }, [queryClient]);

  const login = useCallback(
    async (payload: LoginIn): Promise<SessionOut> => {
      const session = await loginWithPassword(payload);
      if (session.mfa_required) {
        return session;
      }
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return session;
    },
    [queryClient],
  );

  const verifyMfa = useCallback(
    async (code: string): Promise<SessionOut> => {
      const session = await verifyMfaChallenge(code);
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return session;
    },
    [queryClient],
  );

  const logout = useCallback(async (): Promise<void> => {
    await logoutSession();
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    queryClient.setQueryData(CURRENT_USER_KEY, null);
  }, [queryClient]);

  const logoutAll = useCallback(async (): Promise<void> => {
    await logoutAllSessions();
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    queryClient.setQueryData(CURRENT_USER_KEY, null);
  }, [queryClient]);

  const switchOrganization = useCallback(
    async (orgId: string): Promise<SessionOut> => {
      const session = await switchActiveOrg(orgId);
      // Clear cached org-scoped queries so zero stale tenant data lingers in browser memory.
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return session;
    },
    [queryClient],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user: meQuery.data ?? null,
      isLoading: meQuery.isLoading,
      isAuthenticated: Boolean(meQuery.data),
      login,
      verifyMfa,
      logout,
      logoutAll,
      switchOrganization,
      refreshUser,
    }),
    [
      meQuery.data,
      meQuery.isLoading,
      login,
      verifyMfa,
      logout,
      logoutAll,
      switchOrganization,
      refreshUser,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
