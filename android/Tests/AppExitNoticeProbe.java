package de.molli.picochess.original;
import java.nio.file.Files;
import java.io.File;
public final class AppExitNoticeProbe {
 public static void main(String[] args)throws Exception {
  File dir=Files.createTempDirectory("pico-exit-").toFile();
  String a=new String(new char[64]).replace('\0','a'),b=new String(new char[64]).replace('\0','b');
  if(AppExitNotice.matches(dir,a))throw new AssertionError("Crash mistaken for exit");
  AppExitNotice.mark(dir,a);
  if(!AppExitNotice.matches(dir,a)||AppExitNotice.matches(dir,b))throw new AssertionError("Session ownership lost");
  AppExitNotice.mark(dir,b);
  if(!AppExitNotice.matches(dir,b)||AppExitNotice.matches(dir,a))throw new AssertionError("Stale session accepted");
  Files.write(new File(dir,"user-exit.session").toPath(),new byte[]{1,2});
  if(AppExitNotice.matches(dir,b))throw new AssertionError("Truncated marker accepted");
  Files.delete(new File(dir,"user-exit.session").toPath());Files.delete(dir.toPath());
  System.out.println("AppExitNotice PASS");
 }
}
