import { forwardRef, type InputHTMLAttributes, useId } from "react";

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  error?: string;
  hint?: string;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, error, hint, id, className = "", ...rest },
  ref,
) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const describedBy: string[] = [];
  if (hint) describedBy.push(`${inputId}-hint`);
  if (error) describedBy.push(`${inputId}-error`);

  return (
    <div className="min-w-0 space-y-1.5">
      <label htmlFor={inputId} className="block text-sm font-semibold text-[#221933]">
        {label}
      </label>
      <input
        ref={ref}
        id={inputId}
        aria-invalid={Boolean(error) || undefined}
        aria-describedby={describedBy.length > 0 ? describedBy.join(" ") : undefined}
        className={`block w-full rounded-xl border px-3.5 py-2.5 text-sm text-[#1c1726] shadow-2xs transition placeholder:text-[#867c99] focus:outline-2 focus:outline-offset-0 ${
          error
            ? "border-[#dc4a38] bg-[#fff9f8] focus:border-[#b93829] focus:outline-[#dc4a38]"
            : "border-[#d4cab9] bg-[#fffdf9] focus:border-[#6d28d9] focus:outline-[#6d28d9]"
        } ${className}`}
        {...rest}
      />
      {hint ? (
        <p id={`${inputId}-hint`} className="text-xs text-[#716784]">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={`${inputId}-error`} role="alert" className="text-xs font-semibold text-[#b93829]">
          {error}
        </p>
      ) : null}
    </div>
  );
});
