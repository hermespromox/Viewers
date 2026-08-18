import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AIReviewRestClient, websocketUrl } from '../transport/AIReviewRestClient';
import { AIReviewTransport, TransportSnapshot } from '../transport/AIReviewTransport';
import { mapServerEvent } from '../transport/messageMapping';
import { executeViewerTool } from '../toolBridge';

type Finding = { id: string; label?: string; status?: string; image_id?: string; viewer_context?: any; [key: string]: any };
type TimelineItem = { id: string; text: string; time: string };
const buttonClass = 'rounded border border-primary-main px-2 py-1 text-xs text-primary-light hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-50';
const disconnected: TransportSnapshot = { status: 'disconnected' };
const upsertFinding = (items: Finding[], finding: Finding) => [...items.filter(item => item.id !== finding.id), finding];

export default function AIReviewPanel({ commandsManager }: any) {
  const config = (window as any).config?.aiAgent || {};
  const baseUrl = config.baseUrl || config.restUrl || 'http://localhost:8000';
  const restClient = useMemo(() => new AIReviewRestClient(baseUrl), [baseUrl]);
  const transportRef = useRef<AIReviewTransport>();
  const contextsRef = useRef<Record<string, any>>({});
  const [connection, setConnection] = useState<TransportSnapshot>(disconnected);
  const [sessionId, setSessionId] = useState<string>();
  const [findings, setFindings] = useState<Finding[]>([]);
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);
  const [running, setRunning] = useState(false);
  const [safetyAccepted, setSafetyAccepted] = useState(false);
  const [editingId, setEditingId] = useState<string>();
  const [editLabel, setEditLabel] = useState('');
  const addTimeline = (text: string) => setTimeline(items => [...items, { id: `${Date.now()}-${items.length}`, text, time: new Date().toLocaleTimeString() }]);

  const restoreViewport = async () => {
    try { await commandsManager.runCommand('aiEndReview'); }
    catch (error) { addTimeline(error instanceof Error ? `Viewport restore failed: ${error.message}` : 'Viewport restore failed'); }
  };

  useEffect(() => () => {
    transportRef.current?.disconnect();
    void commandsManager.runCommand('aiEndReview');
  }, [commandsManager]);

  const refreshFindings = async (activeSessionId: string) => {
    const latest = await restClient.listFindings(activeSessionId);
    setFindings((latest || []).map((finding: Finding) => ({
      ...finding,
      viewer_context: finding.viewer_context || contextsRef.current[finding.image_id || ''],
    })));
  };

  const attachTransport = (transport: AIReviewTransport, activeSessionId: string) => {
    transport.subscribe(setConnection);
    transport.onMessage(async message => {
      const mapped = mapServerEvent(message);
      if (mapped.kind === 'tool') {
        addTimeline(`Tool: ${mapped.name}`);
        try {
          const output: any = await executeViewerTool(commandsManager, mapped.name, mapped.arguments);
          const result = output.result || output;
          if (mapped.name === 'mark_finding' && result?.image_id && result?.viewer_context) {
            contextsRef.current[result.image_id] = result.viewer_context;
          }
          transport.send({
            type: 'tool.result', call_id: mapped.callId, result,
            ...(output.image ? { image: output.image } : {}),
            ...(output.images ? { images: output.images } : {}),
          });
        } catch (error) {
          transport.send({ type: 'tool.result', call_id: mapped.callId, result: { ok: false, error: error instanceof Error ? error.message : 'viewer command failed' } });
        }
      } else if (mapped.kind === 'finding') {
        const finding = {
          ...mapped.finding,
          viewer_context: mapped.finding.viewer_context || contextsRef.current[mapped.finding.image_id || ''],
        };
        setFindings(items => upsertFinding(items, finding));
        addTimeline(`Finding: ${finding.label || finding.id}`);
      } else if (mapped.kind === 'finished') {
        setRunning(false);
        await refreshFindings(activeSessionId).catch(() => undefined);
        await restoreViewport();
        addTimeline(`Review completed${mapped.summary ? `: ${mapped.summary}` : ''}`);
      } else if (mapped.type === 'session.failed') {
        setRunning(false);
        await refreshFindings(activeSessionId).catch(() => undefined);
        await restoreViewport();
        addTimeline('Review stopped by an agent guard or service error');
      } else if (mapped.type?.startsWith('finding.')) {
        // Replay/status transition events can contain only an ID. Re-fetch so the
        // UI updates the complete finding rather than manufacturing partial state.
        await refreshFindings(activeSessionId).catch(error => addTimeline(error instanceof Error ? error.message : 'Unable to refresh findings'));
        addTimeline(mapped.type);
      }
    });
  };

  const start = async () => {
    if (!safetyAccepted || running) return;
    setRunning(true);
    setFindings([]);
    setTimeline([]);
    contextsRef.current = {};
    try {
      const capture = await commandsManager.runCommand('aiBeginReview');
      const studyId = config.studyId || capture.studyId;
      if (typeof studyId !== 'string' || !/^[A-Za-z0-9._:-]{1,128}$/.test(studyId)) throw new Error('A safe Study Instance UID is required');
      const session = await restClient.createSession(studyId);
      setSessionId(session.id);
      transportRef.current?.disconnect();
      const transport = new AIReviewTransport(websocketUrl(baseUrl, session.id, 1));
      transportRef.current = transport;
      attachTransport(transport, session.id);
      await transport.connect();
      transport.send({ type: 'review.start', viewport: capture.state, image: capture.dataUrl });
      addTimeline(`Review started in reserved viewport ${capture.viewportId}`);
    } catch (error) {
      setRunning(false);
      // Safe even if reservation failed before it was established.
      await restoreViewport();
      addTimeline(error instanceof Error ? error.message : 'Unable to start review');
    }
  };

  const stop = async () => {
    if (!running) return;
    if (sessionId) {
      try { await restClient.stopSession(sessionId); }
      catch (error) { addTimeline(error instanceof Error ? error.message : 'Unable to stop review'); }
    }
    transportRef.current?.disconnect();
    setRunning(false);
    await restoreViewport();
    addTimeline('Review stopped');
  };

  const updateFinding = async (finding: Finding, action: 'confirmed' | 'rejected') => {
    if (!sessionId) return;
    const updated = action === 'confirmed'
      ? await restClient.confirmFinding(sessionId, finding.id)
      : await restClient.rejectFinding(sessionId, finding.id);
    const complete = { ...updated, viewer_context: finding.viewer_context };
    setFindings(items => upsertFinding(items, complete));
    commandsManager.runCommand('aiUpdateFinding', { finding: complete, status: action });
  };

  const saveEdit = async (finding: Finding) => {
    const label = editLabel.trim();
    if (!sessionId || !label) return;
    const updated = await restClient.updateFinding(sessionId, finding.id, { label });
    setFindings(items => upsertFinding(items, { ...updated, viewer_context: finding.viewer_context }));
    setEditingId(undefined);
  };

  const reviewAgain = async (finding: Finding) => {
    if (!sessionId) return;
    const updated = await restClient.reviewFinding(sessionId, finding.id, 'Requested another review');
    setFindings(items => upsertFinding(items, { ...updated, viewer_context: finding.viewer_context }));
  };

  return <div className="flex h-full flex-col overflow-y-auto bg-black p-3 text-white">
    <div className="mb-3 rounded border border-yellow-600 bg-yellow-950 p-2 text-xs text-yellow-200" role="alert"><strong>Research use only.</strong> AI output is experimental, is not a diagnosis, and must be reviewed by a qualified clinician.</div>
    <div className="mb-3"><h2 className="text-base font-semibold">AI Review</h2><div className="text-xs text-gray-400">{connection.status}</div></div>
    {connection.error && <div className="mb-2 text-xs text-red-400">{connection.error}</div>}
    <label className="mb-3 flex items-start gap-2 rounded border border-red-700 bg-red-950 p-2 text-xs text-red-100">
      <input type="checkbox" checked={safetyAccepted} disabled={running} onChange={event => setSafetyAccepted(event.target.checked)} />
      <span>I confirm this study is de-identified, contains no burned-in identifiers, and I accept third-party OpenRouter processing.</span>
    </label>
    {running && <div className="mb-3 rounded border-2 border-orange-500 bg-orange-950 p-2 text-xs font-semibold text-orange-100" role="status">The selected viewport is reserved for the AI agent. Do not use it until the review stops; its prior state will then be restored.</div>}
    <div className="mb-4 flex gap-2"><button className={buttonClass} onClick={start} disabled={running || !safetyAccepted}>Start review</button><button className={buttonClass} onClick={stop} disabled={!running}>Stop</button></div>
    <section className="mb-4"><h3 className="mb-2 text-sm font-semibold">Findings ({findings.length})</h3>{!findings.length && <div className="text-xs text-gray-500">No AI findings received.</div>}
      {findings.map(finding => <article key={finding.id} className="mb-2 rounded border border-gray-700 bg-gray-900 p-2">
        {editingId === finding.id ? <div className="mb-2"><input aria-label="Finding label" className="w-full rounded bg-gray-800 px-2 py-1 text-sm" value={editLabel} maxLength={200} onChange={event => setEditLabel(event.target.value)} /><div className="mt-1 flex gap-1"><button className={buttonClass} disabled={!editLabel.trim()} onClick={() => saveEdit(finding)}>Save</button><button className={buttonClass} onClick={() => setEditingId(undefined)}>Cancel</button></div></div> : <div className="text-sm font-medium">{finding.label || finding.id}</div>}
        <div className="my-1 text-xs text-primary-light">{finding.status}</div>
        <div className="flex flex-wrap gap-1"><button className={buttonClass} disabled={running} onClick={() => commandsManager.runCommand('aiOpenFinding', { finding })}>Open</button><button className={buttonClass} disabled={running} onClick={() => { setEditingId(finding.id); setEditLabel(finding.label || ''); }}>Edit</button><button className={buttonClass} disabled={running} onClick={() => reviewAgain(finding)}>Review Again</button><button className={buttonClass} disabled={running} onClick={() => updateFinding(finding, 'confirmed')}>Confirm</button><button className={buttonClass} disabled={running} onClick={() => updateFinding(finding, 'rejected')}>Reject</button></div>
      </article>)}
    </section>
    <section><h3 className="mb-2 text-sm font-semibold">Action timeline</h3><ol className="space-y-1 text-xs text-gray-300">{timeline.map(item => <li key={item.id}><span className="mr-2 text-gray-500">{item.time}</span>{item.text}</li>)}</ol></section>
  </div>;
}
