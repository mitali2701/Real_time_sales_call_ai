import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useEffect, useMemo } from "react";
import { ApiError, subscribeUnauthorized } from "../../api/client";
import {
  fetchCurrentUser,
  getMfaSessionChallenge,
  loginWithPassword,
  logoutAllSessions,
  logoutSession,
  switchActiveOrg,
  verifyMfaChallenge,
} from "../../api/endpoints";
import type { LoginIn, MeOut, SessionOut } from "../../api/types";
import { clearCsrfToken, getCsrfToken } from "../../lib/csrf";
import { AuthContext, type AuthContextValue } from "./auth-context";

const CURRENT_USER_KEY = ["auth", "me"] as const;

function isCurrentUserKey(queryKey: readonly unknown[]): boolean {
  return queryKey.length === 2 && queryKey[0] === "auth" && queryKey[1] === "me";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  const clearNonUserCache = useCallback(() => {
    queryClient.removeQueries({ predicate: (q) => !isCurrentUserKey(q.queryKey) });
  }, [queryClient]);

  useEffect(() => {
    return subscribeUnauthorized(() => {
      if (queryClient.getQueryData<MeOut | null>(CURRENT_USER_KEY)) {
        clearCsrfToken();
        queryClient.setQueryData(CURRENT_USER_KEY, null);
        clearNonUserCache();
      }
    });
  }, [queryClient, clearNonUserCache]);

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
    retry: (failureCount, err) =>
      failureCount < 2 &&
      err instanceof ApiError &&
      (err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504),
    retryDelay: 2000,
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
        clearNonUserCache();
        return null;
      }
      throw err;
    }
  }, [queryClient, clearNonUserCache]);

  const login = useCallback(
    async (payload: LoginIn): Promise<SessionOut> => {
      const session = await loginWithPassword(payload);
      if (session.mfa_required) {
        return session;
      }
      clearNonUserCache();
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return session;
    },
    [queryClient, clearNonUserCache],
  );

  const verifyMfa = useCallback(
    async (code: string): Promise<SessionOut> => {
      if (!getCsrfToken()) {
        await getMfaSessionChallenge();
      }
      const session = await verifyMfaChallenge(code);
      clearNonUserCache();
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      return session;
    },
    [queryClient, clearNonUserCache],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await logoutSession();
    } catch {
      // Clear local session state even if server session already expired or network failed.
    } finally {
      clearCsrfToken();
      clearNonUserCache();
      queryClient.setQueryData(CURRENT_USER_KEY, null);
    }
  }, [queryClient, clearNonUserCache]);

  const logoutAll = useCallback(async (): Promise<void> => {
    try {
      await logoutAllSessions();
    } catch {
      // Always sign out local client state on revoke-all attempts.
    } finally {
      clearCsrfToken();
      clearNonUserCache();
      queryClient.setQueryData(CURRENT_USER_KEY, null);
    }
  }, [queryClient, clearNonUserCache]);

  const switchOrganization = useCallback(
    async (orgId: string): Promise<SessionOut> => {
      const session = await switchActiveOrg(orgId);
      // Cancel in-flight org queries, update active user first, then evict stale tenant cache.
      await queryClient.cancelQueries({ predicate: (q) => !isCurrentUserKey(q.queryKey) });
      const me = await fetchCurrentUser();
      queryClient.setQueryData(CURRENT_USER_KEY, me);
      clearNonUserCache();
      return session;
    },
    [queryClient, clearNonUserCache],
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
