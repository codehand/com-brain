const routes = [
    [/^POST \/remember$/, 'remember'],
    [/^POST \/remember\/entry$/, 'remember_entry'],
    [/^POST \/recall$/, 'recall'],
    [/^GET \/recall$/, 'get_recall_history'],
    [/^POST \/search$/, 'search'],
    [/^POST \/forget$/, 'forget'],
    [/^PATCH \/update$/, 'update'],
    [/^POST \/add$/, 'add'],
    [/^POST \/cognify$/, 'cognify'],
    [/^POST \/improve$/, 'improve'],
    [/^POST \/memify$/, 'memify'],
    [/^GET \/datasets$/, 'get_datasets'],
    [/^GET \/datasets\/[^/]+\/data$/, 'get_data'],
    [/^GET \/datasets\/[^/]+\/data\/count$/, 'dataset_count'],
    [/^GET \/datasets\/[^/]+\/data\/[^/]+\/raw$/, 'get_raw_data'],
    [/^GET \/datasets\/[^/]+\/graph$/, 'get_graph'],
    [/^POST \/datasets$/, 'create_dataset'],
    [/^(PUT|PATCH) \/datasets\/[^/]+\/schema$/, 'update_schema'],
    [/^DELETE \/datasets\/[^/]+\/data\/[^/]+$/, 'delete_data'],
    [/^DELETE \/delete$/, 'delete'],
    [/^DELETE \/datasets$/, 'delete_all_datasets'],
    [/^DELETE \/datasets\/[^/]+$/, 'delete_dataset'],
];
const otherOperations = {
    GET: 'other_get',
    HEAD: 'other_head',
    POST: 'other_post',
    PUT: 'other_put',
    PATCH: 'other_patch',
    DELETE: 'other_delete',
};
const operations = routes.map((route) => route[1]).concat(Object.values(otherOperations), 'other');
const statusClasses = ['1xx', '2xx', '3xx', '4xx', '5xx'];
const buckets = [0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, Infinity];
const uiOrigin = /^http:\/\/(shared-memory\.localhost|localhost|127\.0\.0\.1):42864(\/|$)/i;
const datasetId = /^[a-f\d]{8}-[a-f\d]{4}-[a-f\d]{4}-[a-f\d]{4}-[a-f\d]{12}$/;
const maxDatasets = 64;

function observedDatasets(r) {
    const header = r.variables.upstream_http_x_shared_memory_datasets;
    if (!header) {
        return [];
    }
    try {
        // Only the upstream response can supply this header. Cognee adds
        // entries after authorization, with one entry per distinct ID.
        const entries = JSON.parse(header);
        return Array.isArray(entries) ? entries.slice(0, 16) : [];
    } catch (error) {
        r.error('Unable to decode shared memory dataset attribution');
        return [];
    }
}

function record(counters, key, status, bucket, seconds) {
    counters.incr(key + ':' + status, 1, 0);
    counters.incr(key + ':bucket:' + bucket, 1, 0);
    counters.incr(key + ':sum', seconds, 0);
}

function observe(r) {
    const prefix = '/api/v1';
    if (!r.uri.startsWith(prefix + '/') || r.method === 'OPTIONS') {
        return '';
    }

    const request = r.method + ' ' + r.uri.slice(prefix.length).replace(/\/$/, '');
    const route = routes.find((entry) => entry[0].test(request));
    const operation = route ? route[1] : (otherOperations[r.method] || 'other');
    const fromUI = uiOrigin.test(r.headersIn.Origin || '') || uiOrigin.test(r.headersIn.Referer || '');
    const inventory = operation === 'get_datasets';
    if (fromUI && !inventory) {
        return '';
    }

    const seconds = Number(r.variables.request_time);
    const status = r.variables.status[0] + 'xx';
    const bucket = buckets.findIndex((limit) => seconds <= limit);
    if (!fromUI) {
        record(ngx.shared.traffic, operation, status, bucket, seconds);
    }

    const names = ngx.shared.dataset_names;
    observedDatasets(r).forEach((entry) => {
        if (!Array.isArray(entry) || !datasetId.test(entry[0]) || typeof entry[1] !== 'string') {
            return;
        }
        const id = entry[0];
        const name = entry[1];
        const knownName = names.get(id);
        if (knownName === undefined && names.size() >= maxDatasets) {
            return;
        }

        if (knownName !== name) {
            names.set(id, name);
        }
        if (!inventory) {
            record(ngx.shared.dataset_traffic, id + ':' + operation, status, bucket, seconds);
        }
    });
    return '';
}

function escapeLabel(name) {
    return name.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\n');
}

function metrics(r) {
    const requests = 'shared_memory_http_requests_total';
    const duration = 'shared_memory_http_request_duration_seconds';
    const datasetInfo = [
        '# HELP shared_memory_dataset_info Authorized dataset observed by the gateway.',
        '# TYPE shared_memory_dataset_info gauge',
    ];
    const counts = [
        '# HELP ' + requests + ' Completed external API requests by operation and HTTP status class.',
        '# TYPE ' + requests + ' counter',
    ];
    const timings = [
        '# HELP ' + duration + ' Gateway time in seconds for completed external API requests.',
        '# TYPE ' + duration + ' histogram',
    ];

    function writeMetrics(counters, key, labels) {
        statusClasses.forEach((status) => {
            const count = counters.get(key + ':' + status) || 0;
            counts.push(requests + '{' + labels + ',status_class="' + status + '"} ' + count);
        });

        let cumulative = 0;
        for (let index = 0; index < buckets.length; index++) {
            cumulative += counters.get(key + ':bucket:' + index) || 0;
            const limit = buckets[index] === Infinity ? '+Inf' : buckets[index];
            timings.push(duration + '_bucket{' + labels + ',le="' + limit + '"} ' + cumulative);
        }
        timings.push(duration + '_count{' + labels + '} ' + cumulative);
        timings.push(duration + '_sum{' + labels + '} ' + (counters.get(key + ':sum') || 0));
    }

    operations.forEach((operation) => {
        writeMetrics(ngx.shared.traffic, operation, 'operation="' + operation + '"');
    });

    const names = ngx.shared.dataset_names;
    names.keys(maxDatasets).forEach((id) => {
        const datasetLabel = 'dataset_id="' + id + '"';
        datasetInfo.push('shared_memory_dataset_info{' + datasetLabel
            + ',dataset="' + escapeLabel(names.get(id)) + '"} 1');
        operations.forEach((operation) => {
            writeMetrics(ngx.shared.dataset_traffic, id + ':' + operation,
                'operation="' + operation + '",' + datasetLabel);
        });
    });

    r.headersOut['Content-Type'] = 'text/plain; version=0.0.4; charset=utf-8';
    r.return(200, datasetInfo.concat(counts, timings).join('\n') + '\n');
}

export default {observe, metrics};
