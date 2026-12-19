// Édition, plage, copie et collage de la grille (E7c). Un seul crochet porte tout l'état ; `DataTable` ne fait
// que le brancher. Écriture pessimiste : rien n'est affiché comme écrit tant que l'écran n'a pas renvoyé les lignes.
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
  type MouseEvent,
} from "react";

import { cellValue, type TableLanguage } from "../core";
import { navigate, parseCellId, type NavigationLimits } from "../grid/navigation";
import { useStableCallback } from "../grid/use-stable-callback";
import type { GridColumn, GridPosition } from "../grid/types";

import { copyText, plainText } from "./clipboard";
import { runCommit, type Report } from "./commit";
import type { EditProblem, EditView, EditorHandlers, Notice } from "./notice";
import { planClear, planEdits, type EditPlan, type PlanContext, type PlanOutcome } from "./paste";
import { boundsOf, clampRange, fullRange, isDataCell, isSingle, spanOfRow, type CellRange } from "./range";
import { DEFAULT_PASTE_CONFIRM_ABOVE, type EditProps, type RowChange } from "./types";
import { editorText, isEditable, parseEdit, sameValue, wireValue } from "./value";

export type Direction = "down" | "up" | "right" | "left" | "stay";

interface EditorState {
  readonly rowId: string;
  readonly column: number;
  readonly draft: string;
  readonly sending: boolean;
  readonly problem: EditProblem | null;
}

export interface PendingConfirm {
  readonly kind: "paste" | "clear";
  readonly plan: EditPlan;
}

export interface EditGridArgs<Row> {
  readonly props: EditProps<Row>;
  readonly columns: readonly GridColumn<Row>[];
  readonly rows: readonly Row[];
  readonly ids: readonly string[];
  readonly getRowId: (row: Row) => string;
  readonly language: TableLanguage;
  readonly active: GridPosition;
  /** Limites de navigation, lues à la demande (la taille de page vient du DOM). */
  readonly getLimits: () => NavigationLimits;
  readonly moveTo: (next: GridPosition) => void;
  /** Demande de rendre le focus à la cellule active au prochain rendu. */
  readonly requestFocus: () => void;
  readonly scrollToRow: (row: number) => void;
}

/** Touches qui déplacent la sélection (la liste vit dans `navigate`, ici seulement pour la plage). */
function isNavigationKey(key: string): boolean {
  switch (key) {
    case "ArrowUp":
    case "ArrowDown":
    case "ArrowLeft":
    case "ArrowRight":
    case "Home":
    case "End":
    case "PageUp":
    case "PageDown":
      return true;
    default:
      return false;
  }
}

/** Dans un champ de saisie (l'éditeur) : le clavier, la copie et le collage y restent natifs. */
function isFieldTarget(target: EventTarget): boolean {
  for (let node = target instanceof Element ? target : null; node !== null; node = node.parentElement) {
    if (node instanceof HTMLInputElement || node instanceof HTMLSelectElement || node instanceof HTMLTextAreaElement) return true;
  }
  return false;
}

function cellOf(target: EventTarget): GridPosition | null {
  if (!(target instanceof HTMLElement)) return null;
  return parseCellId(target.closest<HTMLElement>("[data-cell]")?.dataset.cell);
}

export function useEditGrid<Row>(args: EditGridArgs<Row>) {
  const { props, columns, rows, ids, getRowId, language, active } = args;
  const { onCommit, editingDisabled = false, getRowVersion, decimalSeparator } = props;
  const confirmAbove = props.confirmPasteAbove ?? DEFAULT_PASTE_CONFIRM_ABOVE;
  const canEdit = onCommit !== undefined;
  const cellSelection = props.cellSelection ?? canEdit;

  const [editor, setEditor] = useState<EditorState | null>(null);
  const [rawRange, setRange] = useState<CellRange | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [confirm, setConfirm] = useState<PendingConfirm | null>(null);
  const pending = useRef(false);
  const abort = useRef<AbortController | null>(null);
  const closing = useRef(false);
  const drag = useRef<GridPosition | null>(null);
  const messageId = useId();

  // La plage n'a de sens que tant que la cellule active est DANS la plage (ancre, ou Ctrl+A) : si le focus part
  // ailleurs (clic, Tab, programme), elle est périmée et ignorée.
  const range = useMemo(() => {
    if (rawRange === null) return null;
    const { top, bottom, left, right } = boundsOf(rawRange);
    const inside = active.row >= top && active.row <= bottom && active.column >= left && active.column <= right;
    return inside ? clampRange(rawRange, rows.length, columns.length) : null;
  }, [rawRange, active.row, active.column, rows.length, columns.length]);
  const editorRow = editor === null ? -1 : ids.indexOf(editor.rowId);
  const open = editor !== null && editorRow >= 0;

  useEffect(
    () => () => {
      abort.current?.abort();
    },
    [],
  );
  useEffect(() => {
    const stop = () => {
      drag.current = null;
    };
    document.addEventListener("mouseup", stop);
    return () => {
      document.removeEventListener("mouseup", stop);
    };
  }, []);

  const context = (): PlanContext<Row> => ({ rows, columns, getRowId, ...(getRowVersion === undefined ? {} : { getRowVersion }) });
  const say = (next: Notice | null) => {
    setNotice(next);
  };

  // --- envoi ---------------------------------------------------------------------------------------
  const send = async (changes: readonly RowChange[]): Promise<Report | null> => {
    if (onCommit === undefined || pending.current) return null;
    pending.current = true;
    const controller = new AbortController();
    abort.current = controller;
    try {
      return await runCommit(onCommit, changes, controller.signal);
    } finally {
      pending.current = false;
      abort.current = null;
    }
  };

  const rowNumbers = (report: Report): ReadonlyMap<string, number> =>
    new Map(report.rows.map((row) => [row.rowId, ids.indexOf(row.rowId) + 1]));

  /** `closing` neutralise la perte de focus provoquée par la fermeture elle-même. */
  const closeEditor = () => {
    closing.current = true;
    setEditor(null);
  };

  // --- éditeur --------------------------------------------------------------------------------------
  const guard = (): "disabled" | "busy" | null => {
    if (editingDisabled) return "disabled";
    return pending.current ? "busy" : null;
  };
  const refuse = (blocked: "disabled" | "busy") => {
    say({ kind: "info", id: blocked === "disabled" ? "editing_disabled" : "busy" });
  };

  const openEditor = (position: GridPosition, initial?: string) => {
    if (!canEdit || !isDataCell(position)) return;
    const blocked = guard();
    if (blocked !== null) { refuse(blocked); return; }
    const column = columns[position.column];
    const row = rows[position.row];
    const rowId = ids[position.row];
    if (column === undefined || row === undefined || rowId === undefined) return;
    if (!isEditable(column)) { say({ kind: "error", code: "read_only_cell" }); return; }
    closing.current = false;
    say(null);
    const typed = initial !== undefined && column.type !== "enum";
    setEditor({ rowId, column: position.column, draft: typed ? initial : editorText(column, row, language), sending: false, problem: null });
  };

  const stepFrom = (direction: Direction): GridPosition => {
    const limits = args.getLimits();
    const { row, column } = active;
    switch (direction) {
      case "down":
        return { row: Math.min(row + 1, limits.rowCount - 1), column };
      case "up":
        return { row: Math.max(row - 1, 0), column };
      case "right":
        return { row, column: Math.min(column + 1, limits.maxColumn) };
      case "left":
        return { row, column: Math.max(column - 1, 0) };
      case "stay":
        return active;
    }
  };

  /** Valide la forme puis envoie. `refocus` : faux quand le focus est déjà parti ailleurs (perte de focus). */
  const commitEditor = async (direction: Direction, refocus: boolean) => {
    if (editor === null || editor.sending || editorRow < 0) return;
    const column = columns[editor.column];
    const row = rows[editorRow];
    if (column === undefined || row === undefined) return;
    const fail = (problem: EditProblem) => {
      setEditor({ ...editor, problem });
    };
    const parsed = parseEdit(column, row, editor.draft, language);
    if (!parsed.ok) { fail({ kind: "form", code: parsed.code }); return; }
    const finish = () => {
      closeEditor();
      if (refocus) {
        args.requestFocus();
        args.moveTo(stepFrom(direction));
      }
    };
    if (sameValue(parsed.value, cellValue(column, row))) { finish(); return; }
    setEditor({ ...editor, sending: true, problem: null });
    const change: RowChange = { rowId: editor.rowId, version: getRowVersion?.(row) ?? null, values: { [column.id]: wireValue(parsed.value) } };
    const report = await send([change]);
    if (report === null) { fail({ kind: "unknown" }); return; }
    const status = report.rows[0];
    const back = (problem: EditProblem) => {
      setEditor((current) => (current?.rowId === editor.rowId ? { ...editor, sending: false, problem } : current));
    };
    switch (status?.status) {
      case "ok":
        say({ kind: "info", id: "saved" });
        { finish(); return; }
      case "aborted":
        say({ kind: "info", id: "aborted" });
        { finish(); return; }
      case "stale":
        { back({ kind: "stale" }); return; }
      case "rejected":
        { back({ kind: "rejected", message: status.message ?? "" }); return; }
      case "network":
        { back({ kind: "network" }); return; }
      default:
        { back({ kind: "unknown" }); return; }
    }
  };

  const cancelEditor = () => {
    if (editor?.sending === true) abort.current?.abort();
    else {
      closeEditor();
      args.requestFocus();
    }
  };

  const onEditorKeyDown = useStableCallback((event: KeyboardEvent<HTMLElement>) => {
    const { key, shiftKey } = event;
    if (key === "Enter") {
      event.preventDefault();
      void commitEditor(shiftKey ? "up" : "down", true);
    } else if (key === "Tab") {
      event.preventDefault();
      void commitEditor(shiftKey ? "left" : "right", true);
    } else if (key === "Escape") {
      event.preventDefault();
      cancelEditor();
    }
  });
  const onEditorBlur = useStableCallback(() => {
    // Perte de focus = valider si la valeur a changé ET que la forme est valide ; sinon l'éditeur reste ouvert.
    if (closing.current || editor === null || editor.sending) return;
    void commitEditor("stay", false);
  });
  const onEditorChange = useStableCallback((text: string) => {
    setEditor((current) => (current === null || current.sending ? current : { ...current, draft: text, problem: null }));
  });
  const handlers = useMemo<EditorHandlers>(
    () => ({ onChange: onEditorChange, onKeyDown: onEditorKeyDown, onBlur: onEditorBlur }),
    [onEditorChange, onEditorKeyDown, onEditorBlur],
  );

  // --- plans, collage, effacement ---------------------------------------------------------------------
  const apply = async (plan: EditPlan) => {
    say({ kind: "info", id: "sending" });
    const report = await send(plan.changes);
    if (report === null) { say({ kind: "info", id: "busy" }); return; }
    say({ kind: "report", report, rowNumbers: rowNumbers(report) });
  };

  const run = (kind: PendingConfirm["kind"], outcome: PlanOutcome) => {
    if (!outcome.ok) {
      // Effacer UNE cellule refusée : le code seul suffit ; sinon, la liste (ligne, colonne, code).
      const single = kind === "clear" && outcome.issueCount === 1 ? outcome.issues[0] : undefined;
      if (single !== undefined) say({ kind: "error", code: single.code });
      else say({ kind: "refused", operation: kind, code: outcome.code, issues: outcome.issues, issueCount: outcome.issueCount });
      return;
    }
    if (outcome.plan.cellCount === 0) { say({ kind: "info", id: "nothing_to_change" }); return; }
    if (outcome.plan.cellCount > confirmAbove) {
      say(null);
      setConfirm({ kind, plan: outcome.plan }); return;
    }
    void apply(outcome.plan);
  };

  const selected = (): CellRange | null => {
    if (!isDataCell(active)) return null;
    return range ?? { anchor: active, focus: active };
  };

  const startPaste = (text: string) => {
    const target = selected();
    if (target === null) return;
    const blocked = guard();
    if (blocked !== null) { refuse(blocked); return; }
    const { top, left } = boundsOf(target);
    run("paste", planEdits(text, { ...context(), language, anchor: { row: top, column: left } }));
  };

  const startClear = () => {
    const target = selected();
    if (target === null) return;
    const blocked = guard();
    if (blocked !== null) { refuse(blocked); return; }
    run("clear", planClear(boundsOf(target), context()));
  };

  const confirmPending = () => {
    if (confirm === null) return;
    setConfirm(null);
    void apply(confirm.plan);
    args.requestFocus();
  };
  const cancelPending = () => {
    setConfirm(null);
    args.requestFocus();
  };

  // --- plage -----------------------------------------------------------------------------------------
  const extend = (key: string, ctrl: boolean) => {
    const from = range?.focus ?? active;
    const next = navigate(from, key, ctrl, args.getLimits());
    if (next === null) return;
    const focus = { row: Math.max(next.row, 0), column: Math.max(next.column, 0) };
    args.scrollToRow(focus.row);
    setRange({ anchor: active, focus });
  };

  /** Touche pressée sur une cellule de données (hors éditeur). Vrai si elle est consommée. */
  const onKeyDown = (event: KeyboardEvent<HTMLElement>, position: GridPosition, rowSelectable = false): boolean => {
    if (!isDataCell(position)) return false;
    // Espace coche la ligne quand les lignes sont sélectionnables (E7b) ; Ctrl+A y reste aux lignes hors `cellSelection`.
    const { key, shiftKey, altKey } = event;
    const ctrl = event.ctrlKey || event.metaKey;
    if (cellSelection && isNavigationKey(key)) {
      if (shiftKey) {
        extend(key, ctrl);
        return true;
      }
      setRange(null);
      return false;
    }
    if (cellSelection && ctrl && key.toLowerCase() === "a") {
      const all = fullRange(rows.length, columns.length);
      setRange(all);
      if (all !== null) say({ kind: "selected", cells: rows.length * columns.length });
      return true;
    }
    if (key === "Escape" && range !== null) {
      setRange(null);
      return true;
    }
    if (!canEdit) return false;
    if (key === "F2" || key === "Enter") {
      openEditor(position);
      return true;
    }
    if (key === "Delete" || key === "Backspace") {
      startClear();
      return true;
    }
    if (key.length === 1 && !ctrl && !altKey && !(rowSelectable && key === " ")) {
      openEditor(position, key);
      return true;
    }
    return false;
  };

  const onCopy = (event: ClipboardEvent<HTMLElement>) => {
    if (!cellSelection || isFieldTarget(event.target)) return;
    const target = selected();
    if (target === null) return;
    const bounds = boundsOf(target);
    const text = copyText(rows, columns, bounds, language, decimalSeparator);
    event.clipboardData.setData("text/plain", text);
    event.preventDefault();
    say({ kind: "copied", cells: (bounds.bottom - bounds.top + 1) * (bounds.right - bounds.left + 1) });
  };

  const onPaste = (event: ClipboardEvent<HTMLElement>) => {
    if (!canEdit || isFieldTarget(event.target) || !isDataCell(active)) return;
    event.preventDefault();
    const text = plainText(event.clipboardData);
    if (text !== null) startPaste(text);
  };

  const onMouseDown = (event: MouseEvent<HTMLElement>) => {
    if (!cellSelection || event.button !== 0 || isFieldTarget(event.target)) return;
    const position = cellOf(event.target);
    if (position === null || !isDataCell(position)) { setRange(null); return; }
    if (event.shiftKey && isDataCell(active)) {
      event.preventDefault();
      setRange({ anchor: active, focus: position }); return;
    }
    setRange(null);
    drag.current = position;
  };

  const onMouseOver = (event: MouseEvent<HTMLElement>) => {
    const start = drag.current;
    if (start === null || event.buttons !== 1) return;
    const position = cellOf(event.target);
    if (position === null || !isDataCell(position)) return;
    setRange({ anchor: start, focus: position });
  };

  const onDoubleClick = (event: MouseEvent<HTMLElement>) => {
    if (isFieldTarget(event.target)) return;
    const position = cellOf(event.target);
    if (position !== null) openEditor(position);
  };

  const view = useMemo<EditView | null>(
    () =>
      editor === null || !open
        ? null
        : {
            column: editor.column,
            draft: editor.draft,
            sending: editor.sending,
            problem: editor.problem,
            describedBy: editor.problem === null ? null : messageId,
          },
    [editor, open, messageId],
  );

  const rowSpan = useCallback((row: number) => spanOfRow(range, row), [range]);

  return {
    cellSelection,
    canEdit,
    editing: view,
    editingRow: open ? editorRow : -1,
    messageId,
    handlers,
    range,
    rangeIsSingle: range === null || isSingle(range),
    rowSpan,
    notice,
    confirm,
    confirmThreshold: confirmAbove,
    confirmPending,
    cancelPending,
    onKeyDown,
    onCopy,
    onPaste,
    onMouseDown,
    onMouseOver,
    onDoubleClick,
  };
}

export type EditGrid = ReturnType<typeof useEditGrid>;
