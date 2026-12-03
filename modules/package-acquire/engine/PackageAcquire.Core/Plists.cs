using System.Buffers.Binary;
using System.Text;
using System.Xml;
using System.Xml.Linq;

namespace PackageAcquire;

public static class Plists
{
    public static object? Read(byte[] data)
    {
        if (data.Length > 8 * 1024 * 1024) throw new InvalidDataException("plist 超过解析上限");
        if (data.AsSpan().StartsWith("bplist00"u8)) return new BinaryReader(data).ReadRoot();
        using var stream = new MemoryStream(data);
        using var xml = XmlReader.Create(stream, new XmlReaderSettings { DtdProcessing = DtdProcessing.Ignore, XmlResolver = null, MaxCharactersInDocument = 8 * 1024 * 1024 });
        var root = XDocument.Load(xml).Root ?? throw new InvalidDataException("清单为空");
        return Element(root.Name.LocalName == "plist" ? root.Elements().First() : root, 0);
    }
    static object? Element(XElement element, int depth)
    {
        if (depth > 64) throw new InvalidDataException("清单层级过深");
        switch (element.Name.LocalName)
        {
            case "dict":
                var children = element.Elements().ToList(); var dict = new Dictionary<string, object?>();
                if (children.Count % 2 != 0) throw new InvalidDataException("清单字典不完整");
                for (int i = 0; i < children.Count; i += 2)
                { if (children[i].Name.LocalName != "key") throw new InvalidDataException("无效字典键"); dict[children[i].Value] = Element(children[i + 1], depth + 1); }
                return dict;
            case "array": return element.Elements().Select(x => Element(x, depth + 1)).ToList();
            case "true": return true;
            case "false": return false;
            case "string": case "integer": case "real": return element.Value;
            default: return null;
        }
    }
    public static string? Text(Dictionary<string, object?> dict, string key) => dict.TryGetValue(key, out var value) ? value as string : null;
    sealed class BinaryReader(byte[] bytes)
    {
        int offsetSize, referenceSize, count, visits;
        long table;
        readonly HashSet<int> active = [];
        ulong Number(long offset, int width)
        {
            if (width < 1 || width > 8 || offset < 0 || offset > bytes.Length - width) throw new InvalidDataException("二进制清单越界");
            ulong result = 0; for (int i = 0; i < width; i++) result = (result << 8) | bytes[offset + i]; return result;
        }
        public object? ReadRoot()
        {
            if (bytes.Length < 40) throw new InvalidDataException("二进制清单截断");
            int trailer = bytes.Length - 32; offsetSize = bytes[trailer + 6]; referenceSize = bytes[trailer + 7];
            count = checked((int)Number(trailer + 8, 8)); table = checked((long)Number(trailer + 24, 8));
            if (count < 1 || count > 100000 || table < 8 || offsetSize is < 1 or > 8 || referenceSize is < 1 or > 8 || table + (long)count * offsetSize > trailer) throw new InvalidDataException("二进制清单索引无效");
            return Object(checked((int)Number(trailer + 16, 8)), 0);
        }
        int Length(ref long pos, int inline)
        {
            if (inline < 15) return inline;
            byte marker = checked((byte)Number(pos++, 1));
            if ((marker >> 4) != 1 || (marker & 15) > 3) throw new InvalidDataException("二进制清单长度无效");
            int width = 1 << (marker & 15); int n = checked((int)Number(pos, width)); pos += width;
            if (n > 8 * 1024 * 1024) throw new InvalidDataException("二进制清单对象过大"); return n;
        }
        object? Object(int index, int depth)
        {
            if (index < 0 || index >= count || depth > 64 || ++visits > 200000 || !active.Add(index)) throw new InvalidDataException("清单循环或过深");
            try
            {
                long pos = checked((long)Number(table + (long)index * offsetSize, offsetSize));
                if (pos < 8 || pos >= table) throw new InvalidDataException("清单对象偏移错误");
                int marker = (int)Number(pos++, 1), type = marker >> 4, info = marker & 15;
                if (type == 0) return info == 9 ? true : info == 8 ? false : null;
                if (type == 1) return info <= 3 ? Number(pos, 1 << info).ToString() : throw new InvalidDataException("数值过大");
                if (type is 2 or 3 or 4 or 8) return null;
                int n = Length(ref pos, info);
                if (type is 5 or 6 or 7)
                {
                    int size = checked(n * (type == 6 ? 2 : 1));
                    if (size > 8 * 1024 * 1024 || pos + size > table) throw new InvalidDataException("字符串越界");
                    return (type == 6 ? Encoding.BigEndianUnicode : Encoding.UTF8).GetString(bytes, checked((int)pos), size);
                }
                if (type is 10 or 13)
                {
                    if (n > 100000 || pos + (long)n * referenceSize * (type == 13 ? 2 : 1) > table) throw new InvalidDataException("集合越界");
                    int Ref(long p) => checked((int)Number(p, referenceSize));
                    if (type == 10) { var list = new List<object?>(); for (int i = 0; i < n; i++) list.Add(Object(Ref(pos + (long)i * referenceSize), depth + 1)); return list; }
                    var dict = new Dictionary<string, object?>();
                    for (int i = 0; i < n; i++) { var key = Object(Ref(pos + (long)i * referenceSize), depth + 1) as string ?? throw new InvalidDataException("非字符串键"); dict[key] = Object(Ref(pos + (long)(i + n) * referenceSize), depth + 1); }
                    return dict;
                }
                throw new InvalidDataException("未知清单类型");
            }
            finally { active.Remove(index); }
        }
    }
}
