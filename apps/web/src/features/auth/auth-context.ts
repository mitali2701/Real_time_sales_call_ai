import { createContext, useContext } from "react";
import type { LoginIn, MeOut, SessionOut } from "../../api/types";

export interface AuthContextValue {
  user: MeOut | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (payload: LoginIn) => Promise<SessionOut>;
  verifyMfa: (code: string) => Promise<SessionOut>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  switchOrganization: (orgId: string) => Promise<SessionOut>;
  refreshUser: () => Promise<MeOut | null>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return ctx;
}
