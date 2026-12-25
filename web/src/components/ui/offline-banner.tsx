/** Bandeau hors ligne : contour en pointillé et texte écrit. */
export function OfflineBanner({ message }: { readonly message: string }) {
  return (
    <p role="status" className="m-3 rounded-carte border border-dashed border-noir-75 bg-blanc px-4 py-2 text-noir-75">
      {message}
    </p>
  );
}
