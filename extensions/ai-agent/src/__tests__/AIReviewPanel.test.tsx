import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server.node';
import AIReviewPanel from '../components/AIReviewPanel';

describe('AI review safety UI', () => {
  it('requires explicit de-identification and third-party processing consent before start', () => {
    (global as any).fetch = jest.fn();
    const html = renderToStaticMarkup(<AIReviewPanel commandsManager={{ runCommand: jest.fn() }} />);
    expect(html).toContain('type="checkbox"');
    expect(html).toContain('study is de-identified');
    expect(html).toContain('no burned-in identifiers');
    expect(html).toContain('third-party OpenRouter processing');
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Start review<\/button>/);
  });
});
