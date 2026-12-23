// Firmament.exe: unpacks the app and its own Python once per version, then runs it in this console.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

static class Launcher
{
    static int Main(string[] args)
    {
        try { Console.OutputEncoding = new UTF8Encoding(false); Console.Title = "Firmament"; } catch (IOException) { }
        try { return Run(args); }
        catch (Exception e)
        {
            Console.Error.WriteLine("No s'ha pogut obrir Firmament: " + e.Message);
            Pause();
            return 1;
        }
    }

    // After a double click the window closes with the program, and the reason with it.
    static void Pause()
    {
        if (!Console.IsInputRedirected) { Console.Error.WriteLine("Prem Retorn per tancar."); Console.ReadLine(); }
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
        using (Process python = Process.Start(start)) 
        {
            python.WaitForExit();
            if (python.ExitCode != 0 && python.ExitCode != unchecked((int)0xC000013A)) Pause();  // not after Ctrl+C
            return python.ExitCode;
        }
    }

    static string Version()
    {
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("version"))) return r.ReadToEnd().Trim();
    }

    static void Unpack(string versions, string home)
    {
        Console.WriteLine("Preparant Firmament. Només passa el primer cop.");
        Directory.CreateDirectory(versions);
        foreach (string old in Directory.GetDirectories(versions, "*.part"))
        {
            Match name = Regex.Match(Path.GetFileName(old), @"^[0-9a-f]{16}(?:\.(\d+))?\.part$");  // left by a start that was cut
            int id;
            if (name.Success && !(int.TryParse(name.Groups[1].Value, out id) && Alive(id))) Remove(old);
        }
        string part = home + "." + Process.GetCurrentProcess().Id + ".part";
        using (var zip = new ZipArchive(Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))) zip.ExtractToDirectory(part);
        for (int tries = 0; ; tries++)
        {
            try { Directory.Move(part, home); break; }
            catch (Exception e)
            {
                if (!(e is IOException || e is UnauthorizedAccessException)) throw;
                if (Directory.Exists(home)) { Remove(part); break; }  // another start got there first
                if (tries == 40) throw;
                Thread.Sleep(250);  // an antivirus may still be reading what was just written
            }
        }
        foreach (string old in Directory.GetDirectories(versions))
        {
            // Only what has the name of a version: nothing else in that folder is ours to remove.
            if (old == home || !Regex.IsMatch(Path.GetFileName(old), "^[0-9a-f]{16}$")) continue;
            // A folder with a program running cannot be renamed: an encode started by an old version keeps its files.
            try { Directory.Move(old, old + ".part"); } catch (IOException) { continue; } catch (UnauthorizedAccessException) { continue; }
            Remove(old + ".part");
        }
    }

    static void Remove(string folder)
    {
        try { Directory.Delete(folder, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    }

    static bool Alive(int pid)
    {
        try { using (Process.GetProcessById(pid)) return true; } catch (ArgumentException) { return false; }
    }

    static string Quote(string[] args)
    {
        var line = new StringBuilder();
        foreach (string a in args)
        {
            string b = Regex.Replace(a, @"(\\*)""", @"$1$1\""");
            line.Append(" \"").Append(Regex.Replace(b, @"(\\+)$", "$1$1")).Append('"');
        }
        return line.ToString();
    }
}
