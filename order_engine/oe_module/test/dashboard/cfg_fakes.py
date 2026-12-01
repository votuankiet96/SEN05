"""Redis GIẢ tối thiểu cho test dashboard/config_store: chỉ các lệnh mà ConfigStore dùng (hgetall, hget, hset, hdel, delete, lpush, ltrim, lindex, lrange, scan_iter, pipeline). `log` ghi lại các lệnh ghi theo thứ tự."""

import fnmatch


class FakeClient:
    def __init__(self):
        self.hashes, self.lists, self.log = {}, {}, []

    def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    def hget(self, key, field):
        return self.hashes.get(key, {}).get(field)

    def hdel(self, key, field):
        self.hashes.get(key, {}).pop(field, None)
        self.log.append(("hdel", key))

    def hset(self, key, field=None, value=None, mapping=None):
        target = self.hashes.setdefault(key, {})
        if mapping:
            target.update({k: str(v) for k, v in mapping.items()})
        if field is not None:
            target[field] = str(value)
        self.log.append(("hset", key))
        return 1

    def delete(self, key):
        self.hashes.pop(key, None)
        self.lists.pop(key, None)
        self.log.append(("delete", key))

    def lpush(self, key, value):
        self.lists.setdefault(key, []).insert(0, value)
        self.log.append(("lpush", key))

    def ltrim(self, key, start, end):
        self.lists[key] = self.lists.get(key, [])[start:end + 1]

    def lindex(self, key, index):
        items = self.lists.get(key, [])
        return items[index] if -len(items) <= index < len(items) else None

    def lrange(self, key, start, end):
        items = self.lists.get(key, [])
        return items[start:] if end == -1 else items[start:end + 1]

    def scan_iter(self, match="*", count=None):
        return iter(sorted(key for key in list(self.hashes) if fnmatch.fnmatch(key, match)))

    def pipeline(self, transaction=True):
        return _Pipe(self)


class _Pipe:
    def __init__(self, client):
        self._client, self._ops = client, []

    def __getattr__(self, name):
        def add(*args, **kwargs):
            self._ops.append((name, args, kwargs))
            return self
        return add

    def execute(self):
        return [getattr(self._client, name)(*args, **kwargs) for name, args, kwargs in self._ops]
