using System.Buffers.Binary;
using System.IO.Compression;
using System.Text;

namespace PackageAcquire;

public static class PackageInspector
{
    public static InspectorResult Inspect(string file)
    {
        try
        {
            using var zip = ZipFile.OpenRead(file);
            if (zip.Entries.Count > 50000) throw new InvalidDataException("容器条目过多");
            if (zip.Entries.Any(e => e.FullName.Contains('\\') || e.FullName.Split('/').Any(p => p is ".." or ".") || e.FullName.StartsWith('/')))
                throw new InvalidDataException("容器含不安全路径");
            var android = zip.Entries.Where(e => e.FullName == "AndroidManifest.xml").ToArray();
            var ios = zip.Entries.Where(e => e.FullName.StartsWith("Payload/", StringComparison.Ordinal) && e.FullName.EndsWith(".app/Info.plist", StringComparison.Ordinal) && e.FullName.Split('/').Length == 3).ToArray();
            if (android.Length > 0 && ios.Length > 0) throw new InvalidDataException("安装包结构存在歧义");
            if (android.Length == 1)
            {
                var info = AndroidManifest(Read(android[0]));
                if (string.IsNullOrWhiteSpace(info.Identifier)) throw new InvalidDataException("未读取到 APK 包名");
                return new(true, info, "APK 容器与清单可读；不等于签名或安装验证");
            }
            if (ios.Length == 1)
            {
                var dict = Plists.Read(Read(ios[0])) as Dictionary<string, object?> ?? throw new InvalidDataException("Info.plist 不是字典");
                var id = Plists.Text(dict, "CFBundleIdentifier"); var exe = Plists.Text(dict, "CFBundleExecutable");
                if (string.IsNullOrWhiteSpace(id) || string.IsNullOrWhiteSpace(exe) || exe.IndexOfAny(['/', '\\']) >= 0 || exe is "." or "..") throw new InvalidDataException("IPA 缺少有效应用标识或可执行文件名");
                var executable = zip.GetEntry(ios[0].FullName[..^"Info.plist".Length] + exe);
                if (executable is null || executable.Length < 4) throw new InvalidDataException("IPA 缺少应用可执行文件");
                using var body = executable.Open(); Span<byte> magic = stackalloc byte[4]; body.ReadExactly(magic);
                uint m = BinaryPrimitives.ReadUInt32LittleEndian(magic);
                if (m is not (0xfeedface or 0xfeedfacf or 0xcefaedfe or 0xcffaedfe or 0xbebafeca or 0xcafebabe or 0xbfbafeca)) throw new InvalidDataException("IPA 可执行文件头无法识别");
                return new(true, new("ipa", id, Plists.Text(dict, "CFBundleShortVersionString") ?? Plists.Text(dict, "CFBundleVersion"), Plists.Text(dict, "CFBundleDisplayName") ?? Plists.Text(dict, "CFBundleName"), "container_readable"), "IPA 容器和元数据可读；未验证签名或可安装性");
            }
            return new(false, null, "不是可识别的 APK/IPA 容器，或包含多个主应用。");
        }
        catch (Exception ex) when (ex is InvalidDataException or IOException or ArgumentException or OverflowException or IndexOutOfRangeException or System.Xml.XmlException)
        { return new(false, null, "文件结构检查失败：" + ex.Message); }
    }
    static byte[] Read(ZipArchiveEntry entry)
    {
        if (entry.Length > 8 * 1024 * 1024) throw new InvalidDataException("包内清单过大");
        using var stream = entry.Open(); var data = new byte[checked((int)entry.Length)]; stream.ReadExactly(data);
        if (stream.ReadByte() != -1) throw new InvalidDataException("包内长度不一致"); return data;
    }
    static PackageInfo AndroidManifest(byte[] b)
    {
        uint U32(int p) { if (p < 0 || p > b.Length - 4) throw new InvalidDataException("AXML 截断"); return BinaryPrimitives.ReadUInt32LittleEndian(b.AsSpan(p, 4)); }
        ushort U16(int p) { if (p < 0 || p > b.Length - 2) throw new InvalidDataException("AXML 截断"); return BinaryPrimitives.ReadUInt16LittleEndian(b.AsSpan(p, 2)); }
        if (b.Length < 8 || U16(0) != 3 || U32(4) != b.Length) throw new InvalidDataException("APK 清单不是 Android 二进制 XML");
        var strings = new List<string>(); string? id = null, version = null, name = null;
        string Str(uint index) => index < strings.Count ? strings[(int)index] : "";
        for (int p = 8; p < b.Length;)
        {
            int type = U16(p), header = U16(p + 2), size = checked((int)U32(p + 4));
            if (header < 8 || size < header || size > b.Length - p) throw new InvalidDataException("AXML 块大小无效");
            int end = p + size;
            if (type == 1)
            {
                if (header < 28) throw new InvalidDataException("字符串池头无效");
                int count = checked((int)U32(p + 8)), start = checked((int)U32(p + 20)); bool utf8 = (U32(p + 16) & 256) != 0;
                if (count > 100000 || start < header || p + (long)header + (long)count * 4 > end) throw new InvalidDataException("字符串池越界");
                int Len8(ref int x) { if (x >= end) throw new InvalidDataException(); int n = b[x++]; if ((n & 128) != 0) { if (x >= end) throw new InvalidDataException(); n = ((n & 127) << 8) | b[x++]; } return n; }
                int Len16(ref int x) { int n = U16(x); x += 2; if ((n & 32768) != 0) { n = ((n & 32767) << 16) | U16(x); x += 2; } return n; }
                for (int i = 0; i < count; i++)
                {
                    int x = checked(p + start + (int)U32(p + header + i * 4));
                    if (x < p || x >= end) throw new InvalidDataException("字符串偏移无效");
                    int len; if (utf8) { Len8(ref x); len = Len8(ref x); } else len = checked(Len16(ref x) * 2);
                    if (len < 0 || len > end - x) throw new InvalidDataException("字符串长度无效"); strings.Add((utf8 ? Encoding.UTF8 : Encoding.Unicode).GetString(b, x, len));
                }
            }
            if (type == 0x102)
            {
                if (size < 36) throw new InvalidDataException("AXML 元素截断");
                string tag = Str(U32(p + 20)); int attrSize = U16(p + 26), count = U16(p + 28), start = p + 16 + U16(p + 24);
                if (attrSize < 20 || start < p + 36 || start + (long)count * attrSize > end) throw new InvalidDataException("AXML 属性越界");
                for (int i = 0; i < count; i++)
                {
                    int a = start + i * attrSize; string key = Str(U32(a + 4)); uint raw = U32(a + 8); byte dataType = b[a + 15]; uint value = U32(a + 16);
                    string? text = raw != uint.MaxValue ? Str(raw) : dataType == 3 ? Str(value) : dataType is 16 or 17 ? value.ToString() : null;
                    if (tag == "manifest" && key == "package") id = text;
                    if (tag == "manifest" && key == "versionName") version = text;
                    if (tag == "application" && key == "label") name = text;
                }
            }
            p = end;
        }
        return new("apk", id, version, name, "container_readable");
    }
}
