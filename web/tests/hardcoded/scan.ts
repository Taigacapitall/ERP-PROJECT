/**
 * Détecteur de chaînes écrites en dur (E1). Principe : REFUS PAR DÉFAUT.
 *
 * Tout littéral contenant une lettre est refusé, sauf dans une position reconnue comme technique.
 * Les textes visibles vivent dans `src/i18n/locales/` et passent par `t()`.
 *
 * 1. Texte JSX : toujours refusé.
 * 2. Littéral affiché comme enfant JSX : refusé, sauf clé passée à `t()`.
 * 3. Attribut JSX : refusé, sauf attribut technique de la liste `TECHNICAL_ATTRIBUTES`.
 * 4. Ailleurs (variables, objets, appels) : accepté seulement s'il a la forme d'un identifiant
 *    technique (ASCII, sans espace, ne commençant pas par une majuscule), ou s'il figure dans
 *    `TECHNICAL_LITERALS`, ou s'il est une classe CSS passée à `cn`/`cva`.
 *
 * Limite connue : un libellé d'un seul mot, en minuscules et sans accent, rangé dans une variable
 * puis affiché, n'est pas détectable (il ressemble à un identifiant).
 */
import ts from "typescript";

export interface Violation {
  readonly file: string;
  readonly line: number;
  readonly text: string;
  readonly rule: "jsx-text" | "jsx-child" | "jsx-attribute" | "literal" | "css-content";
}

const TECHNICAL_ATTRIBUTES = new Set([
  "aria-current",
  "aria-describedby",
  "aria-hidden",
  "aria-labelledby",
  "aria-live",
  "autoComplete",
  "className",
  "htmlFor",
  "id",
  "key",
  "lang",
  "method",
  "name",
  "rel",
  "role",
  "target",
  "to",
  "type",
  "variant",
]);

/** Exceptions exactes, relues une à une. Ne jamais y mettre un texte montré à l'utilisateur. */
export const TECHNICAL_LITERALS: ReadonlySet<string> = new Set([
  "AbortError",
  "ApiProblem",
  "Content-Type",
  "DOM",
  "ETag",
  "GET",
  "HEAD",
  "Idempotency-Key",
  "If-Match",
  "OPTIONS",
  "USD",
  "CDF",
  "UTC",
  "X-CSRF-Token",
  "Z",
]);

const TECHNICAL_SHAPE = /^(?![A-Z])[\x21-\x7E]+$/;
const HAS_LETTER = /\p{L}/u;

function calleeName(node: ts.CallExpression): string {
  const callee = node.expression;
  if (ts.isIdentifier(callee)) return callee.text;
  if (ts.isPropertyAccessExpression(callee)) return callee.name.text;
  return "";
}

/** Le littéral est-il la clé (1er argument) d'un appel à `t()`, directement ou via un ternaire ? */
function isTranslationKey(node: ts.Node): boolean {
  let current: ts.Node = node;
  while (!ts.isSourceFile(current)) {
    const parent: ts.Node = current.parent;
    if (ts.isCallExpression(parent)) {
      return calleeName(parent) === "t" && parent.arguments[0] === current;
    }
    const passthrough =
      ts.isTemplateExpression(parent) ||
      ts.isTemplateSpan(parent) ||
      ts.isParenthesizedExpression(parent) ||
      (ts.isConditionalExpression(parent) && parent.condition !== current);
    if (!passthrough) return false;
    current = parent;
  }
  return false;
}

/** Position qui n'est jamais affichée : import, type, nom de propriété, comparaison, `case`. */
function isStructural(node: ts.Node): boolean {
  const parent = node.parent;
  if (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent)) return true;
  if (ts.isModuleDeclaration(parent) || ts.isExternalModuleReference(parent)) return true;
  if (ts.isLiteralTypeNode(parent)) return true;
  if ((ts.isPropertyAssignment(parent) || ts.isPropertySignature(parent)) && parent.name === node) {
    return true;
  }
  if (ts.isElementAccessExpression(parent) && parent.argumentExpression === node) return true;
  if (ts.isCaseClause(parent)) return true;
  if (ts.isBinaryExpression(parent)) {
    const kind = parent.operatorToken.kind;
    return (
      kind === ts.SyntaxKind.EqualsEqualsEqualsToken ||
      kind === ts.SyntaxKind.ExclamationEqualsEqualsToken ||
      kind === ts.SyntaxKind.InKeyword
    );
  }
  return false;
}

type Context =
  | { readonly kind: "attribute"; readonly name: string }
  | { readonly kind: "child" }
  | { readonly kind: "code"; readonly classNames: boolean };

/** Remonte jusqu'à l'attribut ou l'enfant JSX qui contient le littéral, s'il y en a un. */
function contextOf(node: ts.Node): Context {
  let classNames = false;
  for (let current = node.parent; !ts.isSourceFile(current); current = current.parent) {
    if (ts.isCallExpression(current) && ["cn", "cva"].includes(calleeName(current))) {
      classNames = true;
    }
    if (ts.isJsxAttribute(current)) {
      const name = current.name.getText();
      // Un gestionnaire (`onClick`…) n'affiche rien par lui-même : ses littéraux sont du code.
      return /^on[A-Z]/.test(name) ? { kind: "code", classNames } : { kind: "attribute", name };
    }
    if (ts.isJsxExpression(current)) {
      const holder = current.parent;
      if (ts.isJsxElement(holder) || ts.isJsxFragment(holder)) return { kind: "child" };
    }
    // Une fonction écrite dans du JSX (gestionnaire, map) : ses littéraux sont du code.
    if (ts.isBlock(current)) break;
  }
  return { kind: "code", classNames };
}

function literalText(node: ts.Node): string | null {
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return node.text;
  if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
    return node.text;
  }
  return null;
}

export function scanSource(file: string, source: string): Violation[] {
  const kind = file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, kind);
  const violations: Violation[] = [];

  const report = (node: ts.Node, text: string, rule: Violation["rule"]) => {
    const line = tree.getLineAndCharacterOfPosition(node.getStart(tree)).line + 1;
    violations.push({ file, line, text: text.trim(), rule });
  };

  const visit = (node: ts.Node): void => {
    if (ts.isJsxText(node)) {
      // Les entités (&nbsp; &copy;) ne comptent pas comme du texte, sauf si elles en entourent.
      const text = node.text.replace(/&#?\w+;/g, "");
      if (HAS_LETTER.test(text)) report(node, node.text, "jsx-text");
    }
    const text = literalText(node);
    if (text !== null && HAS_LETTER.test(text)) {
      // Les morceaux d'un gabarit sont jugés à la place du gabarit entier.
      const anchor = ts.isTemplateHead(node)
        ? node.parent
        : ts.isTemplateMiddle(node) || ts.isTemplateTail(node)
          ? node.parent.parent
          : node;
      if (!isTranslationKey(anchor) && !isStructural(anchor)) {
        const context = contextOf(anchor);
        if (context.kind === "attribute") {
          const technical =
            TECHNICAL_ATTRIBUTES.has(context.name) || context.name.startsWith("data-");
          if (!technical) report(node, text, "jsx-attribute");
        } else if (context.kind === "child") {
          report(node, text, "jsx-child");
        } else {
          const allowed =
            context.classNames || TECHNICAL_SHAPE.test(text) || TECHNICAL_LITERALS.has(text);
          if (!allowed) report(node, text, "literal");
        }
      }
    }
    ts.forEachChild(node, visit);
  };

  visit(tree);
  return violations;
}

/** `content:` en CSS affiche du texte : il ne doit contenir aucune lettre. */
export function scanCss(file: string, source: string): Violation[] {
  const violations: Violation[] = [];
  const code = source.replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, " "));
  for (const match of code.matchAll(/(?<![\w-])content\s*:\s*(["'])((?:\\.|(?!\1).)*)\1/g)) {
    const value = match[2] ?? "";
    if (HAS_LETTER.test(value)) {
      const line = code.slice(0, match.index).split("\n").length;
      violations.push({ file, line, text: value, rule: "css-content" });
    }
  }
  return violations;
}
