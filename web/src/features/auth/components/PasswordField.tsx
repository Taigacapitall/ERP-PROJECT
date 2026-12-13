import { useState } from "react";
import { useTranslation } from "react-i18next";

import { TextField, type TextFieldProps } from "./TextField";

/** Champ mot de passe : collage autorisé, bouton afficher/masquer. La valeur ne quitte jamais le composant parent. */
export function PasswordField(props: Omit<TextFieldProps, "type" | "trailing">) {
  const { t } = useTranslation();
  const [visible, setVisible] = useState(false);
  return (
    <TextField
      {...props}
      type={visible ? "text" : "password"}
      trailing={
        <button
          type="button"
          aria-pressed={visible}
          aria-label={visible ? t("auth.login.hidePassword") : t("auth.login.showPassword")}
          onClick={() => {
            setVisible((value) => !value);
          }}
          className="cursor-pointer rounded-pilule border border-bordure-champ px-3 text-t-legende"
        >
          {visible ? t("auth.login.hide") : t("auth.login.show")}
        </button>
      }
    />
  );
}
