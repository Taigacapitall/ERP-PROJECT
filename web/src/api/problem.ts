import type { components } from "./schema";

type ProblemBody = components["schemas"]["Problem"];

/** Erreur d'API (RFC 9457). `code` est le contrat stable ; le reste sert au diagnostic. */
export class ApiProblem extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly fieldErrors: NonNullable<ProblemBody["errors"]>;
  /** Membres d'extension (`permission`, `reason`, `action`, `current_version`…). */
  readonly extensions: Readonly<Record<string, unknown>>;

  constructor(status: number, code: string, body: Record<string, unknown> = {}) {
    super(code);
    this.name = "ApiProblem";
    this.status = status;
    this.code = code;
    this.requestId = typeof body.request_id === "string" ? body.request_id : null;
    this.fieldErrors = Array.isArray(body.errors)
      ? (body.errors as NonNullable<ProblemBody["errors"]>)
      : [];
    this.extensions = body;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Construit l'erreur à partir d'une réponse non réussie, même si son corps n'est pas conforme. */
export async function problemFromResponse(response: Response): Promise<ApiProblem> {
  let body: unknown;
  try {
    body = await response.clone().json();
  } catch {
    body = null;
  }
  const record = isRecord(body) ? body : {};
  const code = typeof record.code === "string" ? record.code : "unexpected_response";
  return new ApiProblem(response.status, code, {
    request_id: response.headers.get("x-request-id"),
    ...record,
  });
}
