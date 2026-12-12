// New project from the selected protocols (node menu "Workflow > New Project
// from Selection"): the CreateTomoProjectDialog in jobs mode, with the
// transport of the ProjectService. The host creates a project with links to
// them (with the same ids, read-only there) and they are locked here while
// it uses them. The selection must include the protocols they need and only
// succeeded ones (checkNewProjectFromProtocols, the missing ones can be
// added in one click).
import { useCallback, useMemo } from "react";

import { useProjectService } from "@/ProjectServiceContext";
import { useProjectRefresh } from "@/context/ProjectRefreshContext";
import type { Id } from "@/services/ProjectService";
import CreateTomoProjectDialog, {
  type TomoProjectValues,
} from "@/components/projects/CreateTomoProjectDialog";

type NewProjectFromProtocolsDialogProps = {
  open: boolean;
  onClose: () => void;
  projectId: Id;
  protocolIds: string[];
};

export default function NewProjectFromProtocolsDialog({
  open,
  onClose,
  projectId,
  protocolIds,
}: NewProjectFromProtocolsDialogProps) {
  const svc = useProjectService();
  const refreshProject = useProjectRefresh();

  const check = useCallback(async (ids: string[]) => {
    if (!svc.checkNewProjectFromProtocols) throw new Error("Not available");
    const c = await svc.checkNewProjectFromProtocols(projectId, ids);
    return { ...c, missing: c.missing ?? [], notSucceeded: c.notSucceeded ?? [] };
  }, [svc, projectId]);

  const create = useCallback(async (values: TomoProjectValues, ids?: string[]) => {
    if (!svc.createProjectFromProtocols) throw new Error("Not available");
    const r = await svc.createProjectFromProtocols(projectId, {
      protocolIds: ids ?? [],
      path: values.processingPath,
      title: values.title,
      description: values.description,
      acquisition: values.acquisition,
      shareTable: values.shareTable,
    });
    // The protocols are locked now (used by the new project)
    refreshProject();
    return { title: r?.title, url: r?.url };
  }, [svc, projectId, refreshProject]);

  const jobs = useMemo(() => ({ protocolIds, check }), [protocolIds, check]);
  const browseRoot = useMemo(() => svc.getProjectBrowserRoot?.bind(svc), [svc]);
  const listDir = useMemo(() => svc.listProjectBrowserDir?.bind(svc), [svc]);
  const previewEntry = useMemo(() => svc.previewProjectBrowserEntry?.bind(svc), [svc]);
  const listUsers = useMemo(() => svc.listShareUsers?.bind(svc), [svc]);

  return (
    <CreateTomoProjectDialog
      open={open}
      onClose={onClose}
      jobs={jobs}
      create={create}
      browseRoot={browseRoot}
      listDir={listDir}
      previewEntry={previewEntry}
      listUsers={listUsers}
    />
  );
}
