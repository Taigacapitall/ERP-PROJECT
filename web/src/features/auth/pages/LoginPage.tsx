import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useSearchParams } from "react-router";

import { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError, type TranslatedError } from "@/i18n/apiErrors";

import { AuthLayout } from "../components/AuthLayout";
import { FormAlert, FormNotice } from "../components/FormAlert";
import { GlassCard } from "../components/GlassCard";
import { PasswordField } from "../components/PasswordField";
import { TextField } from "../components/TextField";
import { completeSignIn } from "../session/actions";
import { useSession } from "../session/context";
import { getDeviceId } from "../session/device";
import { destinationAfterSignIn } from "../session/safe-redirect";
import { resolveGate } from "../session/state";
import { formatCountdown, useCountdown } from "../session/useCountdown";

type Step = "credentials" | "totp";
type Field = "identifier" | "password" | "code";

// Vérification d'ergonomie seulement : le serveur décide (R4).
const LOOKS_LIKE_EMAIL = /^[^\s@]+@[^\s@]+$/;

export function LoginPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const session = useSession();
  const [params] = useSearchParams();
  const suite = params.get("suite");

  const [step, setStep] = useState<Step>("credentials");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [trust, setTrust] = useState(false);
  const [fieldError, setFieldError] = useState<{ field: Field; message: string } | null>(null);
  const [failure, setFailure] = useState<TranslatedError | null>(null);
  const [lockedUntil, setLockedUntil] = useState<number | null>(null);
  const [lockMessage, setLockMessage] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [focusRequest, setFocusRequest] = useState<{ field: Field; tick: number }>({
    field: "identifier",
    tick: 0,
  });

  const identifierRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  const locale = i18n.resolvedLanguage ?? i18n.language;
  const remaining = useCountdown(lockedUntil);
  const locked = lockedUntil !== null && remaining > 0;

  useEffect(() => {
    const refs = { identifier: identifierRef, password: passwordRef, code: codeRef };
    refs[focusRequest.field].current?.focus();
  }, [focusRequest]);

  if (session.status === "authenticated") {
    const gate = resolveGate(session.me, "app");
    return <Navigate to={destinationAfterSignIn(gate.kind === "redirect" ? gate : null, suite)} replace />;
  }

  const focus = (field: Field) => {
    setFocusRequest((current) => ({ field, tick: current.tick + 1 }));
  };

  const validate = (): boolean => {
    const email = identifier.trim();
    if (step === "credentials") {
      if (email === "") {
        setFieldError({ field: "identifier", message: t("auth.validation.identifierRequired") });
        focus("identifier");
        return false;
      }
      if (!LOOKS_LIKE_EMAIL.test(email)) {
        setFieldError({ field: "identifier", message: t("auth.validation.identifierInvalid") });
        focus("identifier");
        return false;
      }
      if (password === "") {
        setFieldError({ field: "password", message: t("auth.validation.passwordRequired") });
        focus("password");
        return false;
      }
    } else if (code.trim() === "") {
      setFieldError({ field: "code", message: t("auth.validation.codeRequired") });
      focus("code");
      return false;
    }
    setFieldError(null);
    return true;
  };

  const handleProblem = (error: unknown) => {
    if (error instanceof ApiProblem) {
      if (error.code === "totp_required") {
        setFailure(null);
        setStep("totp");
        focus("code");
        return;
      }
      if (error.code === "invalid_credentials") {
        setPassword("");
        setFailure(translateError(error, t));
        focus("password");
        return;
      }
      if (error.code === "totp_invalid") {
        setCode("");
        setFailure(translateError(error, t));
        focus("code");
        return;
      }
      if (error.code === "too_many_attempts") {
        setPassword("");
        setCode("");
        const seconds = error.retryAfter;
        setLockedUntil(seconds === null ? null : Date.now() + seconds * 1000);
        setLockMessage(
          seconds === null
            ? t("auth.rateLimit.withoutDelay")
            : t("auth.rateLimit.withDelay", { time: formatCountdown(seconds, locale) }),
        );
        setFailure(null);
        return;
      }
    }
    setFailure(translateError(error, t));
  };

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (pending || locked || !validate()) {
      return;
    }
    setPending(true);
    setFailure(null);
    setLockMessage(null);
    try {
      const { data } = await api.http.POST("/api/v1/auth/login", {
        body: {
          email: identifier.trim(),
          password,
          trust_device: trust,
          ...(trust ? { device_id: getDeviceId() } : {}),
          ...(step === "totp" ? { totp_code: code.trim() } : {}),
        },
      });
      if (data === undefined) {
        throw new ApiProblem(200, "unexpected_response");
      }
      setPassword("");
      setCode("");
      await completeSignIn(queryClient, api, data.csrf_token);
    } catch (error) {
      handleProblem(error);
    } finally {
      setPending(false);
    }
  };

  const backToCredentials = () => {
    setStep("credentials");
    setPassword("");
    setCode("");
    setFailure(null);
    setFieldError(null);
    focus("identifier");
  };

  const errorFor = (field: Field) => (fieldError?.field === field ? fieldError.message : null);
  const notice =
    session.reason === "expired"
      ? t("auth.notice.expired")
      : session.reason === "passwordChanged"
        ? t("auth.notice.passwordChanged")
        : null;

  return (
    <AuthLayout>
      <GlassCard aria-labelledby="titre-connexion">
        <h1 id="titre-connexion" className="font-titre text-t-h2 text-titre">
          {step === "totp" ? t("auth.totp.title") : t("auth.login.title")}
        </h1>
        <p className="text-texte-secondaire">
          {step === "totp" ? t("auth.totp.body") : t("auth.login.subtitle")}
        </p>
        {notice !== null && <FormNotice>{notice}</FormNotice>}
        {failure !== null && <FormAlert reference={failure.reference}>{failure.message}</FormAlert>}
        {lockMessage !== null && (
          <>
            <FormAlert>{lockMessage}</FormAlert>
            {locked && (
              <p role="timer" className="text-t-legende text-texte-secondaire">
                {t("auth.rateLimit.remaining", { time: formatCountdown(remaining, locale) })}
              </p>
            )}
          </>
        )}
        <form
          noValidate
          onSubmit={(event) => void submit(event)}
          aria-busy={pending}
          className="flex flex-col gap-4"
        >
          {step === "credentials" ? (
            <>
              <TextField
                ref={identifierRef}
                label={t("auth.login.identifier")}
                type="email"
                name="username"
                autoComplete="username"
                inputMode="email"
                placeholder={t("auth.login.identifierHint")}
                value={identifier}
                error={errorFor("identifier")}
                onChange={(event) => {
                  setIdentifier(event.target.value);
                }}
              />
              <PasswordField
                ref={passwordRef}
                label={t("auth.login.password")}
                name="password"
                autoComplete="current-password"
                value={password}
                error={errorFor("password")}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
              <label className="flex items-center gap-2 text-texte-secondary">
                <input
                  type="checkbox"
                  checked={trust}
                  onChange={(event) => {
                    setTrust(event.target.checked);
                  }}
                  className="size-4"
                />
                {t("auth.login.trustDevice")}
              </label>
            </>
          ) : (
            <TextField
              ref={codeRef}
              label={t("auth.totp.code")}
              name="totp"
              autoComplete="one-time-code"
              inputMode="numeric"
              value={code}
              error={errorFor("code")}
              onChange={(event) => {
                setCode(event.target.value);
              }}
            />
          )}
          <Button type="submit" size="grand" disabled={pending || locked}>
            {pending
              ? step === "totp"
                ? t("auth.totp.submitting")
                : t("auth.login.submitting")
              : step === "totp"
                ? t("auth.totp.submit")
                : t("auth.login.submit")}
          </Button>
          <p role="status" className="sr-only">
            {pending ? t("auth.login.submitting") : ""}
          </p>
        </form>
        {step === "totp" ? (
          <Button variant="sombre" onClick={backToCredentials}>
            {t("auth.totp.back")}
          </Button>
        ) : (
          <p className="text-center text-t-legende text-texte-secondaire">{t("auth.login.forgot")}</p>
        )}
      </GlassCard>
    </AuthLayout>
  );
}
