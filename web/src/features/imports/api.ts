import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Template = Schemas["ImportTemplateOut"];
export type TemplateId = Schemas["ImportBatchOut"]["template"];
export type Mode = Schemas["ImportBatchOut"]["mode"];
export type Batch = Schemas["ImportBatchOut"];
export type Line = Schemas["ImportLineOut"];
export type LineAction = Line["action"];
export type Mapping = Schemas["ImportMappingOut"];
export type Progress = Schemas["ImportProgressOut"];
export type LineResult = Schemas["ImportLineResultOut"];
export type Choices = Record<string, number | null>;

export const PAGE_SIZE = 50;

/** Module qui possède chaque modèle : sert à masquer ce que l'utilisateur ne peut pas faire (le serveur revérifie). */
export const TEMPLATE_MODULE: Record<TemplateId, "ventes" | "achats" | "stock"> = {
  customers: "ventes",
  suppliers: "achats",
  articles: "stock",
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

/** Envoi multipart : le navigateur écrit lui-même la frontière. */
function upload(file: File) {
  const form = new FormData();
  form.append("file", file);
  return { body: { file: "" }, bodySerializer: () => form };
}

const batchPath = (batchId: string) => ({ params: { path: { batch_id: batchId } } });

export async function listTemplates(api: ApiClient) {
  return required((await api.http.GET("/api/v1/imports/templates")).data).templates;
}

export async function downloadTemplate(api: ApiClient, templateId: TemplateId, language: "fr" | "en") {
  const options = { params: { path: { template_id: templateId }, query: { lang: language } }, parseAs: "blob" as const };
  return required<Blob>((await api.http.GET("/api/v1/imports/templates/{template_id}", options)).data);
}

export async function inspectFile(api: ApiClient, file: File) {
  return required((await api.http.POST("/api/v1/imports/inspect", upload(file))).data);
}

export async function proposeMapping(api: ApiClient, template: TemplateId, headers: string[], choices: Choices) {
  return required((await api.http.POST("/api/v1/imports/mapping", { body: { template, headers, choices } })).data);
}

export async function createBatch(api: ApiClient, file: File, template: TemplateId, mode: Mode, choices: Choices) {
  const query = { template, mode, choices: JSON.stringify(choices) };
  return required((await api.http.POST("/api/v1/imports/batches", { params: { query }, ...upload(file) })).data);
}

export async function listBatches(api: ApiClient) {
  return required((await api.http.GET("/api/v1/imports/batches")).data).batches;
}

export async function getBatch(api: ApiClient, batchId: string) {
  return required((await api.http.GET("/api/v1/imports/batches/{batch_id}", batchPath(batchId))).data);
}

export async function listLines(api: ApiClient, batchId: string, after: number, action: LineAction | null) {
  const query = { after, limit: PAGE_SIZE, ...(action === null ? {} : { action }) };
  const options = { params: { path: { batch_id: batchId }, query } };
  return required((await api.http.GET("/api/v1/imports/batches/{batch_id}/lines", options)).data);
}

export async function cancelBatch(api: ApiClient, batchId: string) {
  return required((await api.http.POST("/api/v1/imports/batches/{batch_id}/cancel", batchPath(batchId))).data);
}

export async function confirmBatch(api: ApiClient, batchId: string) {
  return required((await api.http.POST("/api/v1/imports/batches/{batch_id}/confirm", batchPath(batchId))).data);
}

export async function getProgress(api: ApiClient, batchId: string) {
  return required((await api.http.GET("/api/v1/imports/batches/{batch_id}/progress", batchPath(batchId))).data);
}

export async function listResults(api: ApiClient, batchId: string, after: number) {
  const options = { params: { path: { batch_id: batchId }, query: { after, limit: PAGE_SIZE } } };
  return required((await api.http.GET("/api/v1/imports/batches/{batch_id}/results", options)).data);
}

export async function downloadReport(api: ApiClient, batchId: string, kind: "preview" | "results") {
  const options = { ...batchPath(batchId), parseAs: "blob" as const };
  const answer =
    kind === "preview"
      ? await api.http.GET("/api/v1/imports/batches/{batch_id}/report.csv", options)
      : await api.http.GET("/api/v1/imports/batches/{batch_id}/results.csv", options);
  return required<Blob>(answer.data);
}
