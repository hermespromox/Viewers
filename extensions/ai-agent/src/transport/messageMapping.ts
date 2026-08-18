export type MappedServerEvent =
  | { kind: 'finding'; finding: any }
  | { kind: 'finished'; summary?: string }
  | { kind: 'tool'; callId: string; name: string; arguments: Record<string, any> }
  | { kind: 'status'; type: string; data: any };

export function mapServerEvent(message: any): MappedServerEvent {
  const data = message?.data || {};
  if (message?.type === 'finding.created' || message?.type === 'finding.updated' ||
      (message?.type?.startsWith('finding.') && data.finding)) {
    return { kind: 'finding', finding: data.finding || data };
  }
  if (message?.type === 'session.finished') {
    return { kind: 'finished', summary: data.summary };
  }
  if (message?.type === 'tool.requested') {
    return {
      kind: 'tool',
      callId: data.call_id,
      name: data.name,
      arguments: data.arguments || {},
    };
  }
  return { kind: 'status', type: message?.type || 'unknown', data };
}
