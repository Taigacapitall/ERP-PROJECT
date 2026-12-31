/** Signal interne : la licence a pu changer côté Rust. */
export const LICENCE_CHANGED = "vorpal:licence";

/** Signale chaque écriture qui a reçu une réponse (acceptée ou refusée) : la licence a pu changer. */
export function signalWrites(send: (request: Request) => Promise<Response>): (request: Request) => Promise<Response> {
  return async (request) => {
    const response = await send(request);
    if (request.method !== "GET" && request.method !== "HEAD") window.dispatchEvent(new Event(LICENCE_CHANGED));
    return response;
  };
}
