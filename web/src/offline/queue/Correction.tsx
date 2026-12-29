import type { Operation } from "@vorpal/offline-core";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

import { fieldLabel, fields, withField } from "./fields";

export function Correction({ operation, onSend }: { operation: Operation; onSend: (body: Operation["body"]) => void }) {
  const { t } = useTranslation();
  const [body, setBody] = useState<Operation["body"]>(operation.body);
  return (
    <details>
      <summary>{t("queue.correct")}</summary>
      <div className="flex flex-col gap-2 py-2">
        {fields(body).map(([path, text]) => (
          <label key={path} className="flex flex-col text-t-legende">
            {fieldLabel(path, t)}
            <input
              className="rounded-champ border border-filet p-2"
              value={text}
              onChange={(event) => {
                setBody(withField(body, path.split("."), event.target.value) as Operation["body"]);
              }}
            />
          </label>
        ))}
        <Button
          variant="contour"
          onClick={() => {
            onSend(body);
          }}
        >
          {t("queue.resend")}
        </Button>
      </div>
    </details>
  );
}
