// Firmament.exe: unpacks the app and its own Python once per version, then runs it in this console.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

static class Launcher
{
    static int Main(string[] args)
    {
        try { Console.OutputEncoding = new UTF8Encoding(false); Console.Title = "Firmament"; } catch (IOException) { }
        try { return Run(args); }
        catch (Exception e)
        {
            Console.Error.WriteLine("No s'ha pogut obrir Firmament: " + e.Message);
            if (!Console.IsInputRedirected) { Console.Error.WriteLine("Prem Retorn per tancar."); Console.ReadLine(); }
            return 1;
        }
    }

    static int Run(string[] args)
    {
        string data = Environment.GetEnvironmentVariable("FIRMAMENT_DATA");
        if (string.IsNullOrEmpty(data))
            data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Firmament");
        string versions = Path.Combine(data, "app"), home = Path.Combine(versions, Version());
        if (!Directory.Exists(home)) Unpack(versions, home);

        var start = new ProcessStartInfo(Path.Combine(home, "python", "python.exe"), "-B -u -m server" + Quote(args));
        start.WorkingDirectory = Path.Combine(home, "app");
        start.UseShellExecute = false;
        // Only our own Python: nothing of another one on this PC. The encodes it starts inherit this.
        // Set on this process: start.EnvironmentVariables fails when a name is there twice in different case.
        Environment.SetEnvironmentVariable("PYTHONHOME", null);
        Environment.SetEnvironmentVariable("PYTHONPATH", null);
        Environment.SetEnvironmentVariable("PYTHONNOUSERSITE", "1");
        Environment.SetEnvironmentVariable("PYTHONUTF8", "1");
        Environment.SetEnvironmentVariable("FIRMAMENT_DATA", data);
        Console.CancelKeyPress += delegate(object s, ConsoleCancelEventArgs e) { e.Cancel = true; };  // Python closes, then we do
        using (Process python = Process.Start(start)) { python.WaitForExit(); return python.ExitCode; }
    }

    static string Version()
    {
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("version"))) return r.ReadToEnd().Trim();
    }

    static void Unpack(string versions, string home)
    {
        Console.WriteLine("Preparant Firmament. Només passa el primer cop.");
        Directory.CreateDirectory(versions);
        string part = home + "." + Process.GetCurrentProcess().Id + ".part";
        using (var zip = new ZipArchive(Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))) zip.ExtractToDirectory(part);
        try { Directory.Move(part, home); }
        catch (IOException) { if (!Directory.Exists(home)) throw; Directory.Delete(part, true); }  // another start got there first
        foreach (string old in Directory.GetDirectories(versions))
        {
            if (old == home || old.EndsWith(".part")) continue;
            // A folder with a program running cannot be renamed: an encode started by an old version keeps its files.
            try { Directory.Move(old, old + ".part"); Directory.Delete(old + ".part", true); }
            catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    static string Quote(string[] args)
    {
        var line = new StringBuilder();
        foreach (string a in args)
        {
            string b = System.Text.RegularExpressions.Regex.Replace(a, @"(\\*)""", @"$1$1\""");
            line.Append(" \"").Append(System.Text.RegularExpressions.Regex.Replace(b, @"(\\+)$", "$1$1")).Append('"');
        }
        return line.ToString();
    }
}
