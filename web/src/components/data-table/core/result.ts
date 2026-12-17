import type { ErrorCode, Failure, Result } from "../types";

export const ok = <T>(value: T): Result<T> => ({ ok: true, value });
export const fail = (code: ErrorCode): Failure => ({ ok: false, code });
