export interface ProtocolNode {
  id: string;
  parents: string[];
  children: string[];
  label: string;
  title: string;
  runName: string;
  comment: string; 
  status: string;
  parameters: Record<string, any>;
  cpuTime: string;
  elapsedTime: string;
  // Changes with every new run (restarts the local elapsed timer)
  elapsedSessionId?: string;
  elapsedRuns?: ProtocolRunTiming[];
  // Pending launch (no run started yet) and its time in the queue (seconds)
  launched?: string;
  queued?: number | null;
  // Id of the cluster job of a launched or running job submitted to a queue
  clusterJobId?: string;
  // Process id and host of a job run locally (not in a cluster)
  localPid?: string;
  localHost?: string;
  // localPid is the schedule watcher of a scheduled job (waiting for inputs)
  localScheduled?: boolean;
  // Read-only link to a job of another project (imported), see importedFrom
  readOnly?: boolean;
  importedFrom?: ProtocolImportInfo | null;
  // Other projects that use this job (it can not be changed here)
  exportedTo?: ProtocolExportInfo[];
  stepsDone: string;
  numberOfSteps: string;
  outputs: any;
  inputs: any;
  tags: string[];
}
// Timing of one run of a protocol, elapsed and queued (from launched to
// start) are in seconds (null when unknown, e.g. the job was killed)
export interface ProtocolRunTiming {
  launched?: string;
  queued?: number | null;
  start?: string;
  end?: string;
  elapsed?: number | null;
  status?: string;
}

// Project a read-only (imported) protocol comes from. locked: the source
// keeps it unchanged while this project uses it.
export interface ProtocolImportInfo {
  id?: string;
  source: string;
  created?: string;
  user?: string;
  locked?: boolean;
}

// Another project that uses a protocol (export), id to release it
export interface ProtocolExportInfo {
  id: string;
  target: string;
  created?: string;
  user?: string;
}
