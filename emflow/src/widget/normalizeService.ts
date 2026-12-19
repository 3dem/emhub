// src/widget/normalizeService.ts
//
// Adapts the service object provided by the host (EMhub's `svc`) to the
// ProjectService interface used by the viewer: maps alternative method names
// and fills harmless defaults for optional methods the host does not implement.
import type { ProjectService } from "@/services/ProjectService";

function createMissingServiceMethodError(methodName: string) {
  return new Error(
    `emflow: service is missing required method '${methodName}'`,
  );
}

export function normalizeServiceAPI(srv: any): ProjectService {
  if (!srv || typeof srv !== "object") {
    throw new Error("emflow: invalid service object");
  }

  const normalized: any = { ...srv };

  const mapFn = (to: string, ...cands: string[]) => {
    if (typeof normalized[to] === "function") return;
    for (const c of cands) {
      if (typeof normalized[c] === "function") {
        normalized[to] = normalized[c].bind(normalized);
        return;
      }
    }
  };

  const ensureFn = (name: string, impl: (...args: any[]) => any) => {
    if (typeof normalized[name] !== "function") {
      normalized[name] = impl;
    }
  };

  const callWithFallbackArgs = async <T,>(
    fn: (...args: any[]) => Promise<T>,
    primaryArgs: any[],
    fallbackArgs?: any[],
  ): Promise<T> => {
    try {
      return await fn.apply(normalized, primaryArgs);
    } catch (err) {
      if (!fallbackArgs) throw err;
      try {
        return await fn.apply(normalized, fallbackArgs);
      } catch {
        throw err;
      }
    }
  };

  mapFn("resolveBackendUrl", "resolveBackendUrl");
  mapFn("fetchJsonUrl", "fetchJsonUrl");
  mapFn("fetchBlobObjectUrl", "fetchBlobObjectUrl");

  mapFn("fetchList", "listProjects", "list", "fetch");
  mapFn("fetchProject", "getProject", "fetchOne", "get");
  mapFn("createProject", "createProject", "create", "newProject");
  mapFn("importProject", "importProject");
  mapFn("renameProject", "renameProject", "rename", "updateProject");
  mapFn("deleteProject", "deleteProject", "delete", "remove", "removeProject");

  mapFn("fetchProjectThumbnailItems", "fetchProjectThumbnailItems", "listProjectThumbnailItems");
  mapFn(
    "fetchProjectThumbnailObjectUrl",
    "fetchProjectThumbnailObjectUrl",
    "fetchProjectThumbnail",
    "getProjectThumbnailObjectUrl",
  );

  mapFn("fetchWorkflows", "listProjectWorkflows", "listWorkflows", "fetchWorkflows");
  mapFn("loadWorkflow", "applyWorkflow", "applyTemplateToProject", "runWorkflowOnProject");
  mapFn("saveWorkflow", "saveWorkflow");

  mapFn("fetchProtocolDetails", "getProtocol", "getProtocolDetails");
  mapFn("fetchProtocolRuntimeSummaries","fetchProtocolRuntimeSummaries","getProtocolRuntimeSummaries",);
  mapFn("fetchNewProtocolDetails", "getNewProtocol", "newProtocol");
  mapFn("loadProtocols", "listProtocols", "fetchProtocols", "getProtocols");
  mapFn("executeProtocol", "runProtocol", "launchProtocol", "execute");
  mapFn("saveProtocol", "persistProtocol", "storeProtocol", "save");
  mapFn("renameProtocol", "renameProtocol");
  mapFn("duplicateProtocol", "duplicateProtocol");
  mapFn("deleteProtocol", "deleteProtocol");
  mapFn("restartAll", "restartAll");
  mapFn("continueAll", "continueAll");
  mapFn("resetFrom", "resetFrom");
  mapFn("stopProtocol", "stopProtocol");
  mapFn("setProtocolStatus", "setProtocolStatus");
  mapFn("inspectClusterJob", "inspectClusterJob");

  mapFn("fetchInstanceSettings", "fetchInstanceSettings", "getInstanceSettings");
  mapFn("updateInstanceSettings", "updateInstanceSettings", "patchInstanceSettings");
  mapFn("putInstanceSettings", "putInstanceSettings", "updateInstanceSettings");
  mapFn("patchInstanceSettings", "patchInstanceSettings");
  mapFn("fetchUserSettings", "fetchUserSettings", "getUserSettings");
  mapFn("putUserSettings", "putUserSettings", "updateUserSettings");
  mapFn("patchUserSettings", "patchUserSettings");
  mapFn("fetchEnvironmentVariables", "fetchEnvironmentVariables", "getEnvironmentVariables");
  mapFn("patchEnvironmentVariables", "patchEnvironmentVariables", "updateEnvironmentVariables");
  mapFn("fetchHostSettings", "fetchHostSettings", "getHostSettings");
  mapFn("putHostSettings", "putHostSettings", "updateHostSettings");
  mapFn("patchHostSettings", "patchHostSettings");
  mapFn("fetchProjectEffectiveSettings", "fetchProjectEffectiveSettings", "getProjectEffectiveSettings");

  mapFn("listProjectTags", "listProjectTags", "getProjectTags", "fetchProjectTags", "listTags", "getTags");
  mapFn("createProjectTag", "createProjectTag", "addProjectTag", "createTag", "postProjectTag");
  mapFn("updateProjectTag", "updateProjectTag", "editProjectTag", "patchProjectTag", "updateTag");
  mapFn("deleteProjectTag", "deleteProjectTag", "removeProjectTag", "deleteTag", "removeTag");
  mapFn("listProtocolTagIds", "listProtocolTagIds", "getProtocolTagIds", "fetchProtocolTagIds");
  mapFn("setProtocolTagIds", "setProtocolTagIds", "setProtocolTags", "updateProtocolTagIds", "saveProtocolTagIds");

  mapFn("getNextProtocolSuggestions", "nextProtocolSuggestions");
  mapFn("getContextMenuVisibilityPolicy", "contextMenuVisibilityPolicy");

  mapFn("resolveBrowserPaths", "resolveBrowserPaths", "resolveProtocolStartPath");
  mapFn("listRemoteDirectory", "listRemoteDirectory");
  mapFn("previewProtocolText", "previewProtocolText");
  mapFn("previewRemoteEntry", "previewRemoteEntry");
  mapFn("buildProtocolDownloadUrl", "buildProtocolDownloadUrl");
  mapFn("fetchProtocolInlinePreviewBlob", "previewInlineBlob", "getInlinePreviewBlob", "downloadInlinePreviewBlob");
  mapFn("fetchOutputPreview", "previewOutput", "getOutputPreview");

  mapFn("fetchProtocolLogChannels", "fetchProtocolLogChannels", "getProtocolLogChannels");
  mapFn("fetchProtocolLogsChunk", "fetchProtocolLogsChunk", "getProtocolLogsChunk");

  mapFn("listUsers", "listUsers");
  mapFn("shareProject", "shareProject");
  mapFn("listProjectShares", "listProjectShares");
  mapFn("revokeProjectShare", "revokeProjectShare");
  mapFn("exportProtocols", "exportProtocols");
  mapFn("writeRemoteFile", "writeRemoteFile");
  mapFn(
    "resolveAnalyzeViewer",
    "resolveAnalyzeViewer",
    "resolveAnalyzeOutputViewer",
    "resolveAnalyzeViewerDecision",
    "analyzeViewerResolve",
  );

  const rawExecute = typeof normalized.executeProtocol === "function" ? normalized.executeProtocol : null;
  const rawSave = typeof normalized.saveProtocol === "function" ? normalized.saveProtocol : null;
  const rawListProjectTags = typeof normalized.listProjectTags === "function" ? normalized.listProjectTags : null;
  const rawCreateProjectTag = typeof normalized.createProjectTag === "function" ? normalized.createProjectTag : null;
  const rawUpdateProjectTag = typeof normalized.updateProjectTag === "function" ? normalized.updateProjectTag : null;
  const rawDeleteProjectTag = typeof normalized.deleteProjectTag === "function" ? normalized.deleteProjectTag : null;
  const rawListProtocolTagIds = typeof normalized.listProtocolTagIds === "function" ? normalized.listProtocolTagIds : null;
  const rawSetProtocolTagIds = typeof normalized.setProtocolTagIds === "function" ? normalized.setProtocolTagIds : null;
  const rawGetNextProtocolSuggestions = typeof normalized.getNextProtocolSuggestions === "function" ? normalized.getNextProtocolSuggestions : null;

  ensureFn("fetchList", async () => []);
  ensureFn("fetchProject", async (id: any) => ({
    id,
    name: `Demo Project ${String(id)}`,
    shortName: `demo-${String(id)}`,
    createdAt: new Date().toISOString(),
    status: "idle",
    protocols: [],
  }));
  ensureFn("fetchProtocolDetails", async (_projectId: any, protocolId: any) => ({
    id: protocolId,
    protocolClassName: "DemoProtocol",
    params: {},
  }));
  ensureFn("fetchNewProtocolDetails", async (_projectId: any, protocolClass: string) => ({
    id: "new",
    protocolClassName: protocolClass,
    params: {},
  }));

  ensureFn("loadProtocols", async () => []);
  ensureFn("fetchWorkflows", async () => []);
  ensureFn("loadWorkflow", async () => ({ success: true }));
  ensureFn("saveWorkflow", async () => { throw createMissingServiceMethodError("saveWorkflow"); });
  ensureFn("exportWorkflowProtocols", async () => { throw createMissingServiceMethodError("exportWorkflowProtocols"); });
  ensureFn("importWorkflowProtocols", async () => { throw createMissingServiceMethodError("importWorkflowProtocols"); });
  ensureFn("listProjectTags", async () => []);
  ensureFn("listProtocolTagIds", async () => []);
  ensureFn("createProjectTag", async () => { throw createMissingServiceMethodError("createProjectTag"); });
  ensureFn("updateProjectTag", async () => { throw createMissingServiceMethodError("updateProjectTag"); });
  ensureFn("deleteProjectTag", async () => { throw createMissingServiceMethodError("deleteProjectTag"); });
  ensureFn("setProtocolTagIds", async () => { throw createMissingServiceMethodError("setProtocolTagIds"); });
  ensureFn("executeProtocol", async () => { throw createMissingServiceMethodError("executeProtocol"); });
  ensureFn("saveProtocol", async () => { throw createMissingServiceMethodError("saveProtocol"); });
  ensureFn("resolveAnalyzeViewer", async () => ({ handled: false } as any));
  ensureFn("getNextProtocolSuggestions", async () => []);
  // Without host support no confirmation is needed: continue/restart go through executeProtocol
  ensureFn("getProtocolWorkflowExecutionPreflight", async (_projectId: any, protocolId: any, mode: any) => ({
    protocolId: String(protocolId),
    mode,
    requiresConfirmation: false,
    selectedProtocol: null,
    affectedProtocols: [],
    activeProtocolIds: [],
  }));
  ensureFn("executeProtocolWorkflow", async () => { throw createMissingServiceMethodError("executeProtocolWorkflow"); });
  ensureFn("getContextMenuVisibilityPolicy", async () => ({}));
  ensureFn("fetchProjectThumbnailItems", async () => []);
  ensureFn("fetchWorkflows", async () => []);
  ensureFn("fetchProtocolLogChannels", async () => ({ channels: [] }));
  ensureFn("fetchProtocolLogsChunk", async () => ({ chunks: [] }));
  ensureFn("listUsers", async () => []);
  ensureFn("listProjectShares", async () => []);
  ensureFn("resolveTableViewerAction", async () => ({
    kind: "empty",
    message: "No viewer configured.",
  }));
  ensureFn("executeTableViewerEditAction", async () => ({
    success: false,
    message: "Table edit actions are not configured.",
  }));
  ensureFn("resolveTableViewerChildren", async () => ({ columns: [], rows: [] }));
  ensureFn("loadTableViewerVariant", async () => null);
  ensureFn("resolveViewerLink", async () => null);

  if (rawListProjectTags) {
    normalized.listProjectTags = async (projectId: any) => {
      return await callWithFallbackArgs(rawListProjectTags, [projectId], []);
    };
  }

  if (rawCreateProjectTag) {
    normalized.createProjectTag = async (projectId: any, payload: any) => {
      return await callWithFallbackArgs(rawCreateProjectTag, [projectId, payload], [payload]);
    };
  }

  if (rawUpdateProjectTag) {
    normalized.updateProjectTag = async (projectId: any, tagId: string, payload: any) => {
      return await callWithFallbackArgs(rawUpdateProjectTag, [projectId, tagId, payload], [tagId, payload]);
    };
  }

  if (rawDeleteProjectTag) {
    normalized.deleteProjectTag = async (projectId: any, tagId: string) => {
      return await callWithFallbackArgs(rawDeleteProjectTag, [projectId, tagId], [tagId]);
    };
  }

  if (rawListProtocolTagIds) {
    normalized.listProtocolTagIds = async (projectId: any, protocolId: any) => {
      return await callWithFallbackArgs(rawListProtocolTagIds, [projectId, protocolId], [protocolId]);
    };
  }

  if (rawSetProtocolTagIds) {
    normalized.setProtocolTagIds = async (projectId: any, protocolId: any, tagIds: any) => {
      return await callWithFallbackArgs(rawSetProtocolTagIds, [projectId, protocolId, tagIds], [protocolId, tagIds]);
    };
  }

  if (rawGetNextProtocolSuggestions) {
    normalized.getNextProtocolSuggestions = async (projectId: any, protocolId: any) => {
      return await callWithFallbackArgs(rawGetNextProtocolSuggestions, [projectId, protocolId], [protocolId]);
    };
  }

  normalized.executeProtocol = async (
    projectId: any,
    protocolId: any,
    protocolClassName: string,
    params: any,
    mode: string,
  ) => {
    const fn = rawExecute ?? normalized.executeProtocol;
    try {
      return await fn.call(normalized, projectId, protocolId, protocolClassName, params, mode);
    } catch {
      return await fn.call(normalized, protocolId, protocolClassName, params, mode);
    }
  };

  normalized.saveProtocol = async (
    projectId: any,
    protocolId: any,
    protocolClassName: string,
    params: any,
  ) => {
    const fn = rawSave ?? normalized.saveProtocol;
    try {
      return await fn.call(normalized, projectId, protocolId, protocolClassName, params);
    } catch {
      return await fn.call(normalized, protocolId, protocolClassName, params);
    }
  };

  return normalized as ProjectService;
}
