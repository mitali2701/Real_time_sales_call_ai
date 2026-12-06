interface PasswordStrengthMeterProps {
  password: string;
}

function evaluateStrength(password: string): { score: number; label: string; barClass: string } {
  if (!password) {
    return { score: 0, label: "Enter a password", barClass: "bg-slate-200" };
  }
  let score = 0;
  if (password.length >= 12) score += 1;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score += 1;
  if (/\d/.test(password)) score += 1;
  if (/[^A-Za-z0-9]/.test(password) && password.length >= 16) score += 1;

  if (password.length < 12) {
    return { score: 1, label: "Weak (minimum 12 characters required)", barClass: "bg-red-500" };
  }
  if (score <= 2) {
    return { score: 2, label: "Fair", barClass: "bg-amber-500" };
  }
  if (score === 3) {
    return { score: 3, label: "Good", barClass: "bg-indigo-500" };
  }
  return { score: 4, label: "Strong", barClass: "bg-emerald-600" };
}

export function PasswordStrengthMeter({ password }: PasswordStrengthMeterProps) {
  const { score, label, barClass } = evaluateStrength(password);

  return (
    <div className="space-y-1.5" aria-live="polite">
      <div className="grid grid-cols-4 gap-1.5" aria-hidden="true">
        {[1, 2, 3, 4].map((step) => (
          <div
            key={step}
            className={`h-1.5 rounded-full transition-colors ${
              step <= score ? barClass : "bg-slate-200"
            }`}
          />
        ))}
      </div>
      <p className="text-xs text-slate-600">
        Password strength: <span className="font-medium text-slate-800">{label}</span>
      </p>
    </div>
  );
}
