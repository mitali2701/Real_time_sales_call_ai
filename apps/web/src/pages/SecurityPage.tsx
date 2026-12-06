import { MfaSettingsPanel } from "../features/security/MfaSettingsPanel";

export function SecurityPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Account Security</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage your multi-factor authentication factor and step-up verification status.
        </p>
      </div>
      <MfaSettingsPanel />
    </div>
  );
}
