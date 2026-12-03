using System.Buffers.Binary;
using System.IO.MemoryMappedFiles;
using System.Text.Json;
using System.Text.Json.Nodes;

const uint maxJsonBytes = 1024 * 1024;
const int protocol = 1;
using var input = Console.OpenStandardInput();
using var output = Console.OpenStandardOutput();

JsonObject ReadFrame()
{
    Span<byte> header = stackalloc byte[4];
    input.ReadExactly(header);
    uint length = BinaryPrimitives.ReadUInt32BigEndian(header);
    if (length is 0 or > maxJsonBytes)
        throw new InvalidDataException("Invalid JSON frame length");
    byte[] payload = new byte[(int)length];
    input.ReadExactly(payload);
    return JsonNode.Parse(payload)!.AsObject();
}

void WriteFrame(JsonObject response)
{
    byte[] payload = JsonSerializer.SerializeToUtf8Bytes(response);
    if (payload.Length > maxJsonBytes)
        throw new InvalidDataException("JSON response is too large");
    Span<byte> header = stackalloc byte[4];
    BinaryPrimitives.WriteUInt32BigEndian(header, (uint)payload.Length);
    output.Write(header);
    output.Write(payload);
    output.Flush();
}

void Reply(int sequence, JsonNode? result) => WriteFrame(new JsonObject
{
    ["protocol"] = protocol, ["sequence"] = sequence, ["result"] = result,
});

JsonObject hello = ReadFrame();
if (hello["protocol"]!.GetValue<int>() != protocol
    || hello["method"]!.GetValue<string>() != "hello"
    || hello["args"]!["protocol"]!.GetValue<int>() != protocol)
    throw new InvalidDataException("Unsupported worker protocol");
int sequence = hello["sequence"]!.GetValue<int>();
int slotSamples = hello["args"]!["samples"]!.GetValue<int>();
if (slotSamples is < 1 or > 1048576)
    throw new InvalidDataException("Invalid PCM slot size");
long slotBytes = (long)slotSamples * sizeof(float);
string mappingName = hello["args"]!["shm"]!.GetValue<string>();
using var mapping = MemoryMappedFile.OpenExisting(mappingName, MemoryMappedFileRights.ReadWrite);
using var pcm = mapping.CreateViewAccessor(0, 2 * slotBytes, MemoryMappedFileAccess.ReadWrite);
Reply(sequence, null);

JsonNode manifest = JsonNode.Parse(File.ReadAllText(
    Path.Combine(AppContext.BaseDirectory, "obliviousmic.module.json")))!;
float gain = 1;
var samples = new float[slotSamples];

JsonNode ProcessAudio(JsonNode bundle)
{
    var result = bundle.DeepClone();
    var packets = result["ports"]!["audio"]?.AsArray();
    if (packets is null)
        return result;
    foreach (JsonNode? packet in packets)
    {
        if (packet?["$"]?.GetValue<string>() != "audio")
            throw new InvalidDataException("Expected audio packet");
        int offset = packet["offset"]!.GetValue<int>();
        int frames = packet["frames"]!.GetValue<int>();
        int channels = packet["format"]!["channels"]!.GetValue<int>();
        int count = checked(frames * channels);
        if (offset < 0 || frames < 0 || channels < 1 || count > slotSamples - offset)
            throw new InvalidDataException("Audio packet exceeds slot capacity");
        long position = (long)offset * sizeof(float);
        if (pcm.ReadArray(position, samples, 0, count) != count)
            throw new EndOfStreamException("Incomplete input slot");
        for (int i = 0; i < count; i++)
            samples[i] *= gain;
        pcm.WriteArray(slotBytes + position, samples, 0, count);
    }
    return result;
}

JsonNode ZeroSeconds() => new JsonObject { ["$"] = "fraction", ["n"] = 0, ["d"] = 1 };

while (true)
{
    JsonObject request = ReadFrame();
    int incoming = request["sequence"]!.GetValue<int>();
    if (request["protocol"]!.GetValue<int>() != protocol || incoming != sequence + 1)
        throw new InvalidDataException("Unexpected protocol or sequence");
    sequence = incoming;
    string method = request["method"]!.GetValue<string>();
    JsonArray? arguments = request["args"]?.AsArray();
    try
    {
        JsonNode? result = null;
        switch (method)
        {
            case "describe": result = manifest.DeepClone(); break;
            case "prepare": gain = arguments![1]!["gain"]?.GetValue<float>() ?? 1; break;
            case "update_parameters": gain = arguments![0]!["gain"]?.GetValue<float>() ?? gain; break;
            case "process": result = ProcessAudio(arguments![0]!); break;
            case "report_latency":
                result = new JsonObject
                {
                    ["$"] = "Latency", ["mode"] = "fixed",
                    ["seconds"] = ZeroSeconds(), ["content_delay_seconds"] = ZeroSeconds(),
                };
                break;
            case "flush":
                result = new JsonObject
                {
                    ["$"] = "FlushResult", ["drained"] = true,
                    ["outputs"] = new JsonObject { ["$"] = "bundle", ["ports"] = new JsonObject() },
                };
                break;
            case "start": case "stop": case "reset": case "ping": case "dispose": break;
            default: throw new InvalidDataException("Unknown worker method");
        }
        Reply(sequence, result);
        if (method == "dispose")
            return 0;
    }
    catch (Exception error)
    {
        WriteFrame(new JsonObject
        {
            ["protocol"] = protocol, ["sequence"] = sequence, ["error"] = error.GetType().Name,
        });
        return 1;
    }
}
