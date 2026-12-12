import React from 'react';
import ReactDOM from 'react-dom';
import { act } from 'react-dom/test-utils';
import VoterDashboard from './VoterDashboard.jsx';

function makeFakeJwt(payload) {
  const header = btoa(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const body = btoa(JSON.stringify(payload));
  return `${header}.${body}.sig`;
}

describe('VoterDashboard verification state persistence', () => {
  let container;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
  });

  afterEach(() => {
    ReactDOM.unmountComponentAtNode(container);
    container.remove();
    container = null;
    jest.restoreAllMocks();
  });

  it('shows Not Verified when /api/auth/me reports identity_verified: false', async () => {
    global.fetch = jest.fn((url) => {
      if (url.endsWith('/api/auth/me')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ identity_verified: false, has_voted: false }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ candidates: ['Congress', 'BJP'] }),
      });
    });

    await act(async () => {
      ReactDOM.render(
        <VoterDashboard token={makeFakeJwt({ sub: 'alice', role: 'voter' })} onLogout={jest.fn()} />,
        container
      );
    });

    expect(container.textContent).toContain('Not Verified');
    expect(container.textContent).toContain('Start Identity Verification');
    expect(container.textContent).not.toContain('Cast Your Vote');
  });

  it('shows Verified and ballot form when /api/auth/me reports identity_verified: true', async () => {
    global.fetch = jest.fn((url) => {
      if (url.endsWith('/api/auth/me')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ identity_verified: true, has_voted: false }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ candidates: ['Congress', 'BJP'] }),
      });
    });

    // Even when JWT payload has no `verified` claim, /api/auth/me restores verified state
    await act(async () => {
      ReactDOM.render(
        <VoterDashboard token={makeFakeJwt({ sub: 'alice', role: 'voter' })} onLogout={jest.fn()} />,
        container
      );
    });

    expect(container.textContent).toContain('Verified');
    expect(container.textContent).toContain('Cast Your Vote');
    expect(container.textContent).toContain('Congress');
  });

  it('shows Thank You for Voting when /api/auth/me reports has_voted: true', async () => {
    global.fetch = jest.fn((url) => {
      if (url.endsWith('/api/auth/me')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ identity_verified: true, has_voted: true }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ candidates: ['Congress', 'BJP'] }),
      });
    });

    await act(async () => {
      ReactDOM.render(
        <VoterDashboard token={makeFakeJwt({ sub: 'alice', role: 'voter' })} onLogout={jest.fn()} />,
        container
      );
    });

    expect(container.textContent).toContain('Thank You for Voting!');
  });
});

