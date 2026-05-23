const DEFAULT_OWNER = 'vactioncn';
const DEFAULT_REPO = 'PanoramicMap';
const DEFAULT_BRANCH = 'main';
const DEFAULT_DATA_PATH = 'data.json';

function json(statusCode, payload) {
  return {
    statusCode,
    headers: {
      'Content-Type': 'application/json; charset=utf-8'
    },
    body: JSON.stringify(payload)
  };
}

function isLandscapeState(value) {
  const sections = ['journey', 'roles', 'tools', 'services', 'foundation'];
  return Boolean(
    value &&
    value.items &&
    sections.every((section) => Array.isArray(value.items[section]))
  );
}

async function githubRequest(path, options = {}) {
  const token = process.env.GITHUB_TOKEN;
  const response = await fetch(`https://api.github.com${path}`, {
    ...options,
    headers: {
      Accept: 'application/vnd.github+json',
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
      'User-Agent': 'smart-studio-landscape-netlify-function',
      'X-GitHub-Api-Version': '2022-11-28',
      ...(options.headers || {})
    }
  });

  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const message = data && data.message ? data.message : `GitHub API failed: ${response.status}`;
    const error = new Error(message);
    error.statusCode = response.status;
    throw error;
  }
  return data;
}

exports.handler = async function handler(event) {
  if (event.httpMethod !== 'POST') {
    return json(405, { error: 'Method not allowed' });
  }

  const token = process.env.GITHUB_TOKEN;
  const saveSecret = process.env.SAVE_SECRET;
  if (!token || !saveSecret) {
    return json(500, { error: 'Missing Netlify environment variables' });
  }

  let body;
  try {
    body = JSON.parse(event.body || '{}');
  } catch (error) {
    return json(400, { error: 'Invalid JSON body' });
  }

  if (body.secret !== saveSecret) {
    return json(401, { error: 'Invalid save secret' });
  }

  if (!isLandscapeState(body.state)) {
    return json(400, { error: 'Invalid landscape state' });
  }

  const owner = process.env.GITHUB_OWNER || DEFAULT_OWNER;
  const repo = process.env.GITHUB_REPO || DEFAULT_REPO;
  const branch = process.env.GITHUB_BRANCH || DEFAULT_BRANCH;
  const dataPath = process.env.DATA_PATH || DEFAULT_DATA_PATH;
  const encodedPath = dataPath.split('/').map(encodeURIComponent).join('/');
  const basePath = `/repos/${owner}/${repo}/contents/${encodedPath}`;

  let sha;
  try {
    const current = await githubRequest(`${basePath}?ref=${encodeURIComponent(branch)}`);
    sha = current && current.sha;
  } catch (error) {
    if (error.statusCode !== 404) {
      console.error('Failed to read data file from GitHub', error);
      return json(502, { error: 'Failed to read current data.json' });
    }
  }

  const payload = {
    ...body.state,
    schema: 'smart-studio-landscape-data',
    updatedAt: new Date().toISOString(),
    exportedAt: new Date().toISOString()
  };

  try {
    const result = await githubRequest(basePath, {
      method: 'PUT',
      body: JSON.stringify({
        message: 'Update panoramic map data',
        content: Buffer.from(JSON.stringify(payload, null, 2), 'utf8').toString('base64'),
        branch,
        ...(sha ? { sha } : {})
      })
    });

    return json(200, {
      ok: true,
      commit: result && result.commit && result.commit.sha,
      path: dataPath
    });
  } catch (error) {
    console.error('Failed to write data file to GitHub', error);
    return json(502, { error: 'Failed to update data.json' });
  }
};

