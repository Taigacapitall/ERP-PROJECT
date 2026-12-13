import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError, type TranslatedError } from "@/i18n/apiErrors";

import { AuthLayout } from "../components/AuthLayout";
import { FormAlert } from "../components/FormAlert";
import { GlassCard } from "../components/GlassCard";
import { PasswordField } from "../components/PasswordField";
import { signOutLocally } from "../session/actions";
import { formatCountdown, useCountdown } from "../session/useCountdown";

type Field = "current" | "next" | "confirm";

/**
 * Changement de mot de passe (obligatoire avec un mot de passe temporaire). La politique de mot de passe est celle du
 * serveur : le front n'invente ni règle ni indicateur de force. Après le succès (204) le serveur a révoqué TOUTES les
 * sessions : retour à la connexion.
 */
export function PasswordPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [fieldError, setFieldError] = useState<{ field: Field; message: string } | null>(null);
  const [failure, setFailure] = useState<TranslatedError | null>(null);
  const [lockedUntil, setLockedUntil] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const currentRef = useRef<HTMLInputElement>(null);
  const nextRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);
  const [focusRequest, setFocusRequest] = useState<{ field: Field; tick: number }>({
    field: "current",
    tick: 0,
  });
  const locale = i18n.resolvedLanguage ?? i18n.language;
  const remaining = useCountdown(lockedUntil);
  const locked = lockedUntil !== null && remaining > 0;

  useEffect(() => {
    const refs = { current: currentRef, next: nextRef, confirm: confirmRef };
    refs[focusRequest.field].current?.focus();
  }, [focusRequest]);

  const focus = (field: Field) => {
    setFocusRequest((previous) => ({ field, tick: previous.tick + 1 }));
  };

  const validate = (): boolean => {
    const problem: { field: Field; message: string } | null =
      current === ""
        ? { field: "current", message: t("auth.validation.currentRequired") }
        : next === ""
          ? { field: "next", message: t("auth.validation.newRequired") }
          : confirm === ""
            ? { field: "confirm", message: t("auth.validation.confirmRequired") }
            : confirm !== next
              ? { field: "confirm", message: t("auth.validation.confirmMismatch") }
              : null;
    setFieldError(problem);
    if (problem !== null) {
      focus(problem.field);
    }
    return problem === null;
  };

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (pending || locked || !validate()) {
      return;
    }
    setPending(true);
    setFailure(null);
    try {
      await api.http.POST("/api/v1/auth/password", {
        body: { current_password: current, new_password: next },
      });
      setCurrent("");
      setNext("");
      setConfirm("");
      signOutLocally(queryClient, api, "passwordChanged");
    } catch (error) {
      if (error instanceof ApiProblem && error.code === "too_many_attempts") {
        setLockedUntil(error.retryAfter === null ? null : Date.now() + error.retryAfter * 1000);
      }
      if (error instanceof ApiProblem && error.code === "invalid_credentials") {
        setCurrent("");
        focus("current");
      }
      setFailure(
        translateError(error, t, {
          invalid_credentials: () => t("auth.password.currentWrong"),
        }),
      );
    } finally {
      setPending(false);
    }
  };

  const errorFor = (field: Field) => (fieldError?.field === field ? fieldError.message : null);

  return (
    <AuthLayout>
      <GlassCard aria-labelledby="titre-mot-de-passe">
        <h1 id="titre-mot-de-passe" className="font-titre text-t-h2 text-titre">
          {t("auth.password.title")}
        </h1>
        <p className="text-texte-secondaire">{t("auth.password.body")}</p>
        {failure !== null && <FormAlert reference={failure.reference}>{failure.message}</FormAlert>}
        {locked && (
          <p role="timer" className="text-t-legende text-texte-secondaire">
            {t("auth.rateLimit.remaining", { time: formatCountdown(remaining, locale) })}
          </p>
        )}
        <form noValidate onSubmit={(event) => void submit(event)} aria-busy={pending} className="flex flex-col gap-4">
          <PasswordField
            ref={currentRef}
            label={t("auth.password.current")}
            name="current-password"
            autoComplete="current-password"
            value={current}
            error={errorFor("current")}
            onChange={(event) => {
              setCurrent(event.target.value);
            }}
          />
          <PasswordField
            ref={nextRef}
            label={t("auth.password.next")}
            name="new-password"
            autoComplete="new-password"
            value={next}
            error={errorFor("next")}
            onChange={(event) => {
              setNext(event.target.value);
            }}
          />
          <PasswordField
            ref={confirmRef}
            label={t("auth.password.confirm")}
            name="confirm-password"
            autoComplete="new-password"
            value={confirm}
            error={errorFor("confirm")}
            onChange={(event) => {
              setConfirm(event.target.value);
            }}
          />
          <Button type="submit" size="grand" disabled={pending || locked}>
            {pending ? t("auth.password.submitting") : t("auth.password.submit")}
          </Button>
          <p role="status" className="sr-only">
            {pending ? t("auth.password.submitting") : ""}
          </p>
        </form>
      </GlassCard>
    </AuthLayout>
  );
}
