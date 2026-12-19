import { useTranslation } from "react-i18next";

import type { GridColumn } from "../grid/types";

import type { RowReport } from "./commit";
import type { EditProblem, Notice } from "./notice";
import { MAX_DETAIL_LINES } from "./types";

interface Props<Row> {
  readonly notice: Notice | null;
  readonly problem: EditProblem | null;
  readonly messageId: string;
  readonly columns: readonly GridColumn<Row>[];
}

function useProblemText() {
  const { t } = useTranslation();
  return (problem: EditProblem): string => {
    switch (problem.kind) {
      case "form":
        return t(`dataTable.errors.${problem.code}`);
      case "rejected":
        return problem.message;
      default:
        return t(`dataTable.edit.problem.${problem.kind}`);
    }
  };
}

function rowText(report: RowReport, t: (key: string) => string): string {
  return report.status === "rejected" ? (report.message ?? "") : t(`dataTable.edit.rowStatus.${report.status}`);
}

/**
 * Zone d'état sous la grille : problème de l'éditeur ouvert (cible de `aria-describedby`), refus de collage,
 * résultat ligne par ligne. Les refus et échecs sont une alerte ; le reste est annoncé poliment.
 */
export function EditStatus<Row>({ notice, problem, messageId, columns }: Props<Row>) {
  const { t } = useTranslation();
  const problemText = useProblemText();
  const header = (index: number) => columns[index]?.header ?? "";
  const failed = notice?.kind === "report" ? notice.report.rows.filter((row) => row.status !== "ok").length : 0;
  const alert = notice?.kind === "refused" || notice?.kind === "error" || failed > 0;

  const body = (() => {
    if (notice === null) return null;
    switch (notice.kind) {
      case "error":
        return <p>{t(`dataTable.errors.${notice.code}`)}</p>;
      case "info":
        return <p>{t(`dataTable.edit.notice.${notice.id}`)}</p>;
      case "copied":
        return <p>{t("dataTable.edit.notice.copied", { cells: notice.cells })}</p>;
      case "selected":
        return <p>{t("dataTable.edit.notice.selected", { cells: notice.cells })}</p>;
      case "refused":
        return (
          <>
            <p>
              {notice.code === null
                ? t(notice.operation === "clear" ? "dataTable.edit.refused.clearSummary" : "dataTable.edit.refused.summary", { total: notice.issueCount })
                : `${t("dataTable.edit.refused.whole")} ${t(`dataTable.errors.${notice.code}`)}`}
            </p>
            <ul className="list-disc pl-5">
              {notice.issues.slice(0, MAX_DETAIL_LINES).map((issue) => (
                <li key={`${String(issue.row)}:${String(issue.column)}`}>
                  {t("dataTable.edit.refused.line", {
                    row: issue.row + 1,
                    column: header(issue.column),
                    message: t(`dataTable.errors.${issue.code}`),
                  })}
                </li>
              ))}
            </ul>
            {notice.issueCount > MAX_DETAIL_LINES && (
              <p>{t("dataTable.edit.refused.more", { total: notice.issueCount - MAX_DETAIL_LINES })}</p>
            )}
          </>
        );
      case "report": {
        const { rows, counts } = notice.report;
        return (
          <>
            <p>{t("dataTable.edit.report.summary", { ok: counts.ok, failed: rows.length - counts.ok })}</p>
            {failed > 0 && <p>{t("dataTable.edit.report.partial")}</p>}
            <ul className="list-disc pl-5">
              {rows.slice(0, MAX_DETAIL_LINES).map((row) => (
                <li key={row.rowId}>
                  {t("dataTable.edit.report.line", {
                    row: notice.rowNumbers.get(row.rowId) ?? 0,
                    message: rowText(row, (key) => t(key as "dataTable.edit.rowStatus.ok")),
                  })}
                </li>
              ))}
            </ul>
            {rows.length > MAX_DETAIL_LINES && (
              <p>{t("dataTable.edit.refused.more", { total: rows.length - MAX_DETAIL_LINES })}</p>
            )}
          </>
        );
      }
    }
  })();

  return (
    <>
      {problem !== null && (
        <p id={messageId} role="alert" className="text-t-corps text-titre">
          {problemText(problem)}
        </p>
      )}
      {/* Région polie TOUJOURS présente (une annonce n'est fiable que si la région existe avant son contenu) ;
          les refus et échecs montent dans une alerte distincte, créée avec son contenu. */}
      <div
        role="status"
        aria-live="polite"
        data-edit-notice={alert ? undefined : notice?.kind}
        className={body === null || alert ? "sr-only" : "text-t-corps text-texte"}
      >
        {alert ? null : body}
      </div>
      {alert && (
        <div role="alert" data-edit-notice={notice?.kind} className="text-t-corps text-texte">
          {body}
        </div>
      )}
    </>
  );
}
