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

function observe(r) {
    const prefix = '/api/v1';
    if (!r.uri.startsWith(prefix + '/') || r.method === 'OPTIONS'
        || uiOrigin.test(r.headersIn.Origin || '') || uiOrigin.test(r.headersIn.Referer || '')) {
        return '';
    }

    const request = r.method + ' ' + r.uri.slice(prefix.length).replace(/\/$/, '');
    const route = routes.find((entry) => entry[0].test(request));
    const operation = route ? route[1] : (otherOperations[r.method] || 'other');
    const seconds = Number(r.variables.request_time);
    const status = r.variables.status[0] + 'xx';
    const bucket = buckets.findIndex((limit) => seconds <= limit);
    const counters = ngx.shared.traffic;

    counters.incr(operation + ':' + status, 1, 0);
    counters.incr(operation + ':bucket:' + bucket, 1, 0);
    counters.incr(operation + ':sum', seconds, 0);
    return '';
}

function metrics(r) {
    const requests = 'shared_memory_http_requests_total';
    const duration = 'shared_memory_http_request_duration_seconds';
    const counters = ngx.shared.traffic;
    const counts = [
        '# HELP ' + requests + ' Completed external API requests by operation and HTTP status class.',
        '# TYPE ' + requests + ' counter',
    ];
    const timings = [
        '# HELP ' + duration + ' Gateway time in seconds for completed external API requests.',
        '# TYPE ' + duration + ' histogram',
    ];

    operations.forEach((operation) => {
        const labels = 'operation="' + operation + '"';
        statusClasses.forEach((status) => {
            const count = counters.get(operation + ':' + status) || 0;
            counts.push(requests + '{' + labels + ',status_class="' + status + '"} ' + count);
        });

        let cumulative = 0;
        for (let index = 0; index < buckets.length; index++) {
            cumulative += counters.get(operation + ':bucket:' + index) || 0;
            const limit = buckets[index] === Infinity ? '+Inf' : buckets[index];
            timings.push(duration + '_bucket{' + labels + ',le="' + limit + '"} ' + cumulative);
        }
        timings.push(duration + '_count{' + labels + '} ' + cumulative);
        timings.push(duration + '_sum{' + labels + '} ' + (counters.get(operation + ':sum') || 0));
    });

    r.headersOut['Content-Type'] = 'text/plain; version=0.0.4; charset=utf-8';
    r.return(200, counts.concat(timings).join('\n') + '\n');
}

export default {observe, metrics};
